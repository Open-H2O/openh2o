#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""contrast_check.py: fail when any text on a running site is too faint to read.

Signs in to a running OpenH2O site, visits every page it can reach by GET (the same
crawl, blocked-path rules and one-page-per-URL-shape sampling as scripts/table_check.py,
imported from it, with --per-shape (15) instances of each shape because status colours and
empty states differ record to record), and evaluates scripts/contrast.js on each in the
chosen theme or themes. A text node fails below 4.5:1, or below 3:1 when it is large (24 px,
or 18.66 px at weight 700). Text over a background image or gradient cannot be measured:
it is listed as "unmeasured" and never counted as a pass.

--theme light|dark|both sets localStorage['oh2o-theme'] before each page loads. With
`both`, it also opens a browser with no stored choice and the computer set to light, then
to dark, and fails unless the first page shows data-theme "light" and "dark" in turn
(a first visit follows the computer's setting).

--sanity proves the check can fail: it loads one page, injects a title rule in a colour
that cannot be read on the theme's ground, through the page's own context (the repository
is not touched), and exits 0 only when the check flags it.

It is GET only: it never submits a form or follows a link that changes data. A
host-side developer tool, like scripts/table_check.py: it needs `playwright` in the HOST
Python, never in pyproject.toml. It uses the headless Chrome on :9222 when one is running
(in a context of its own, so another session driving the same Chrome is not disturbed)
and launches a private headless chromium otherwise.

Usage:
  scripts/contrast_check.py --base http://localhost --login you@example.org --theme both
      (the password is read from CONTRAST_CHECK_PASSWORD, never the command line)
  make contrast-check BASE=http://localhost LOGIN=you@example.org THEME=both
"""
import argparse
import json
import os
import sys
from collections import deque
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

from table_check import blocked, links, load, shape, sign_in

HERE = os.path.dirname(os.path.abspath(__file__))
MEASURE = os.path.join(HERE, "contrast.js")
# A colour that cannot be read on the theme's ground, for --sanity.
UNREADABLE = {"dark": "#0E1620", "light": "#EAF0F4"}


def open_browser(pw):
    try:
        return pw.chromium.connect_over_cdp("http://localhost:9222", timeout=8000)
    except Exception:
        return pw.chromium.launch(headless=True)


def new_context(browser, width, theme=None, scheme=None):
    kw = {"ignore_https_errors": True, "viewport": {"width": width, "height": 1000}}
    if scheme:
        kw["color_scheme"] = scheme
    ctx = browser.new_context(**kw)
    if theme:
        ctx.add_init_script(f"try {{ localStorage.setItem('oh2o-theme', '{theme}'); }} catch (e) {{}}")
    return ctx


def on_site(page, base):
    """The address check before every read: still on the site, and not bounced to sign-in."""
    got = urlparse(page.url)
    return got.netloc == urlparse(base).netloc and "/accounts/login" not in got.path


def short(sel, n=70):
    return sel if len(sel) <= n else "..." + sel[-(n - 3):]


def first_visit(pw, base, width):
    """A first visit (no stored pick) follows prefers-color-scheme. Returns the failures."""
    bad = []
    browser = open_browser(pw)
    for scheme in ("light", "dark"):
        ctx = new_context(browser, width, scheme=scheme)
        try:
            page = ctx.new_page()
            page.goto(base + "/accounts/login/", wait_until="networkidle", timeout=45000)
            got = page.evaluate("document.documentElement.dataset.theme || null")
            print(f"first visit, computer set to {scheme}: data-theme = {got}")
            if got != scheme:
                bad.append(f"first visit with the computer set to {scheme} showed data-theme {got!r}")
        finally:
            ctx.close()
    return bad


def sanity(browser, args, password, source, theme):
    ctx = new_context(browser, args.width, theme=theme)
    try:
        page = ctx.new_page()
        sign_in(page, args.base.rstrip("/"), args.login, password, "contrast_check")
        load(page, args.base.rstrip("/") + "/")
        if not on_site(page, args.base):
            sys.exit("contrast_check: the sanity page is not on the site")
        before = page.evaluate(source, {})
        page.add_style_tag(content=f".page-title, h1 {{ color: {UNREADABLE[theme]} !important; }}")
        after = page.evaluate(source, {})
        hit = [f for f in after["failures"] if f["selector"].endswith("page-title") or " h1" in f["selector"] or f["selector"].startswith("h1")]
        print(f"sanity ({theme}): before the injected rule {len(before['failures'])} failures, after {len(after['failures'])}")
        for f in hit:
            print(f"  caught: {f['selector']} {f['text']!r} {f['ratio']}:1 ({f['fg']} on {f['bg']})")
        if not hit:
            sys.exit("contrast_check: SANITY FAILED, the unreadable title was not flagged")
        print("contrast_check: sanity case caught")
    finally:
        ctx.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--base", required=True, help="the site, e.g. http://localhost")
    ap.add_argument("--login", required=True, help="an account that can read every page")
    ap.add_argument("--theme", choices=("light", "dark", "both"), default="both")
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--per-shape", type=int, default=15, help="pages visited of each URL shape")
    ap.add_argument("--cap", type=int, default=400, help="most pages to visit")
    ap.add_argument("--start", nargs="*", default=["/"], help="paths to start from")
    ap.add_argument("--json", help="write every failure and unmeasured item to this file")
    ap.add_argument("--sanity", action="store_true", help="prove the check flags an unreadable title, then stop")
    ap.add_argument("--first-visit", action="store_true", help="also run the first-visit check (always on for --theme both)")
    args = ap.parse_args()
    password = os.environ.get("CONTRAST_CHECK_PASSWORD")
    if not password:
        sys.exit("contrast_check: set CONTRAST_CHECK_PASSWORD to the account's password")
    base = args.base.rstrip("/")
    source = open(MEASURE).read()
    themes = ["light", "dark"] if args.theme == "both" else [args.theme]

    with sync_playwright() as pw:
        browser = open_browser(pw)
        if args.sanity:
            sanity(browser, args, password, source, themes[-1])
            return
        ctxs, pages = {}, {}
        try:
            for t in themes:
                ctxs[t] = new_context(browser, args.width, theme=t)
                pages[t] = ctxs[t].new_page()
                sign_in(pages[t], base, args.login, password, "contrast_check")

            queue, seen = deque(args.start), set(args.start)
            visits = {}
            rows, failures, unmeasured = [], [], []
            visited = 0
            while queue and visited < args.cap:
                path = queue.popleft()
                sh = shape(path)
                if visits.get(sh, 0) >= args.per_shape:
                    continue
                visits[sh] = visits.get(sh, 0) + 1
                ok = True
                results = {}
                for t in themes:
                    page = pages[t]
                    try:
                        resp = load(page, base + path)
                    except Exception as exc:
                        print(f"  could not load {path} ({t}): {str(exc)[:100]}", file=sys.stderr)
                        ok = False
                        break
                    if not on_site(page, base) or not resp or "html" not in resp.headers.get("content-type", ""):
                        ok = False
                        break
                    if t == themes[0]:
                        for link in links(page):
                            if link not in seen and not blocked(link) and not link.endswith(".txt"):
                                seen.add(link)
                                queue.append(link)
                    results[t] = page.evaluate(source, {})
                if not ok:
                    continue
                visited += 1
                for t, r in results.items():
                    rows.append((path, t, r["checked"], len(r["failures"]), len(r["unmeasured"])))
                    for f in r["failures"]:
                        failures.append({"page": path, "theme": t, **f})
                    for u in r["unmeasured"]:
                        unmeasured.append({"page": path, "theme": t, **u})
            fv = first_visit(pw, base, args.width) if (args.theme == "both" or args.first_visit) else []
        finally:
            for c in ctxs.values():
                c.close()

    print(f"contrast_check: {visited} pages visited in {', '.join(themes)} ({len(rows)} page-theme readings)")
    if not visited:
        sys.exit("contrast_check: no page was measured")
    print(f"\n{'page':<58} {'theme':<6} {'texts':>6} {'fail':>5} {'unmeas':>6}")
    for path, t, n, nf, nu in rows:
        print(f"{path[:58]:<58} {t:<6} {n:>6} {nf:>5} {nu:>6}")
    if args.json:
        with open(args.json, "w") as fh:
            json.dump({"pages": visited, "themes": themes, "rows": rows, "failures": failures,
                       "unmeasured": unmeasured, "first_visit": fv}, fh, indent=1)
    print()
    for t in themes:
        tf = [f for f in failures if f["theme"] == t]
        pg = {f["page"] for f in tf}
        print(f"{t}: {len(tf)} failing texts on {len(pg)} of {visited} pages; "
              f"{len([u for u in unmeasured if u['theme'] == t])} unmeasured")
    worst = {}
    for f in failures:
        worst.setdefault((f["page"], f["theme"]), []).append(f)
    for (path, t), fs in sorted(worst.items(), key=lambda kv: -len(kv[1]))[:10]:
        fs.sort(key=lambda f: f["ratio"])
        f = fs[0]
        print(f"FAIL {path} [{t}] {len(fs)} texts; lowest {f['ratio']}:1 {short(f['selector'])} {f['text']!r}")
    for msg in fv:
        print("FAIL " + msg)
    if failures or fv:
        print(f"contrast_check: {len(failures)} failing texts")
        sys.exit(1)
    print("contrast_check: no text too faint to read")


if __name__ == "__main__":
    main()
