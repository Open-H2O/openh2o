#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""look_shots.py: screenshots of a set of pages in both themes, and static copies of them.

The shared screenshot code behind .github/workflows/look.yml. Three subcommands:

  shoot   open a running site in each --browsers entry, sign in, and screenshot every
          page in both themes at 1,440 by 900 (--size sets another window, such as
          390x844 for a phone); also load the sign-in page with the
          computer set to light, then dark, and nothing stored, to see a first visit
          follow it.
  freeze  save each page, in each theme, as a static HTML copy with every /static/ file
          it needs (stylesheets, fonts, images, and what the stylesheets name) under
          one folder, scripts removed, ready for `python -m http.server`.
  serve-shots  screenshot those copies from a plain static server, in each browser.

Each writes PNGs and a look-<label>.json beside them: one record per browser, theme and
page with the font check (`document.fonts.check('13px Inter')`), the faces the page
loaded, the computed font family, the theme the page showed, and the HTTP status.
shoot and serve-shots exit 1 if a page did not load or Inter did not load.

The theme is set before each page loads with an init script that writes
localStorage['oh2o-theme']; a first visit writes nothing and emulates prefers-color-scheme.

Needs `playwright` in the Python that runs it (the workflow installs it; never add it to
pyproject.toml), with the browsers it names installed (chromium, firefox, msedge, and
webkit for Safari's engine).

  LOOK_PASSWORD=... scripts/look_shots.py shoot --base http://localhost --out shots/linux \\
      --label linux --login admin@example.org --browsers chromium,firefox
  LOOK_PASSWORD=... scripts/look_shots.py freeze --base http://localhost --out bundle --login ...
  scripts/look_shots.py serve-shots --bundle bundle --out shots/windows --label windows \\
      --browsers chromium,msedge,firefox
"""
import argparse
import http.server
import json
import os
import re
import socketserver
import sys
import threading
import urllib.parse
import urllib.request

from playwright.sync_api import sync_playwright

VIEW = {"width": 1440, "height": 900}
THEMES = ("light", "dark")
# (name, path, needs sign-in). The sign-in page is the one signed-out page; the rest
# need the account the workflow made.
PAGES = (
    ("home", "/", True),
    ("about", "/about/", True),
    ("help", "/help/getting-started/", True),
    ("signin", "/accounts/login/", False),
    ("dashboard", "/accounting/dashboard/", True),
    ("use-areas", "/parcels/", True),
    ("map", "/map/", True),
)


def launch(pw, name):
    if name == "msedge":
        return pw.chromium.launch(channel="msedge", headless=True)
    return getattr(pw, name).launch(headless=True)


def context(browser, theme=None, scheme=None):
    kw = {"viewport": VIEW, "ignore_https_errors": True}
    if scheme:
        kw["color_scheme"] = scheme
    ctx = browser.new_context(**kw)
    if theme:
        ctx.add_init_script(f"try {{ localStorage.setItem('oh2o-theme', '{theme}'); }} catch (e) {{}}")
    return ctx


def sign_in(page, base, login, password):
    page.goto(base + "/accounts/login/", wait_until="networkidle")
    page.fill("input[name=login]", login)
    page.fill("input[name=password]", password)
    page.click("button[type=submit]")
    page.wait_for_url(lambda u: "/accounts/login" not in u, timeout=30000)


def settle(page):
    """Let fonts load: wait for the network, then for every requested face."""
    page.wait_for_load_state("networkidle")
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(400)


def read(page, browser, theme, name, status, shot):
    return page.evaluate(
        """([browser, theme, name, status, shot]) => ({
            browser, theme, page: name, status, screenshot: shot,
            shown_theme: document.documentElement.dataset.theme || null,
            font_loaded: document.fonts.check('13px Inter'),
            faces_loaded: [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family),
            body_font: getComputedStyle(document.body).fontFamily.slice(0, 60),
        })""",
        [browser, theme, name, status, shot],
    )


def finish(records, out, label):
    with open(os.path.join(out, f"look-{label}.json"), "w") as fh:
        json.dump(records, fh, indent=1)
    bad = [r for r in records if r["status"] != 200 or not r["font_loaded"] or "Inter" not in r["body_font"]]
    print(f"look_shots: {len(records)} readings, {len(bad)} with a problem")
    for r in bad:
        print(f"  PROBLEM {r['browser']} {r['theme']} {r['page']}: status {r['status']}, "
              f"font_loaded {r['font_loaded']}, body {r['body_font']}")
    wrong = [r for r in records if r["theme"] in THEMES and r["shown_theme"] != r["theme"]]
    for r in wrong:
        print(f"  THEME NOT APPLIED {r['browser']} {r['page']}: asked {r['theme']}, page shows {r['shown_theme']}")
    if bad or wrong:
        sys.exit(1)


def label_name(label, browser, theme, page):
    return f"{label}-{browser}-{theme}-{page}"


def shoot(args):
    password = os.environ.get("LOOK_PASSWORD", "")
    os.makedirs(args.out, exist_ok=True)
    records = []
    with sync_playwright() as pw:
        for bname in args.browsers.split(","):
            browser = launch(pw, bname)
            for theme in THEMES:
                ctx_in, ctx_out = context(browser, theme), context(browser, theme)
                pin, pout = ctx_in.new_page(), ctx_out.new_page()
                sign_in(pin, args.base, args.login, password)
                for name, path, signed in PAGES:
                    page = pin if signed else pout
                    resp = page.goto(args.base + path, wait_until="networkidle", timeout=60000)
                    settle(page)
                    shot = f"{label_name(args.label, bname, theme, name)}.png"
                    page.screenshot(path=os.path.join(args.out, shot))
                    records.append(read(page, bname, theme, name, resp.status if resp else 0, shot))
                ctx_in.close()
                ctx_out.close()
            # First visit: nothing stored, the computer says light, then dark.
            for scheme in THEMES:
                ctx = context(browser, scheme=scheme)
                page = ctx.new_page()
                resp = page.goto(args.base + "/accounts/login/", wait_until="networkidle", timeout=60000)
                settle(page)
                shot = f"{label_name(args.label, bname, 'firstvisit-' + scheme, 'signin')}.png"
                page.screenshot(path=os.path.join(args.out, shot))
                rec = read(page, bname, "firstvisit-" + scheme, "signin", resp.status if resp else 0, shot)
                records.append(rec)
                if rec["shown_theme"] != scheme:
                    print(f"  FIRST VISIT {bname}: computer set to {scheme}, page shows {rec['shown_theme']}")
                    rec["status"] = 0  # counts as a problem
                ctx.close()
            browser.close()
    finish(records, args.out, args.label)


URL_IN_CSS = re.compile(r"url\(\s*['\"]?([^'\")]+?)['\"]?\s*\)")


def fetch(base, path, bundle, done):
    clean = urllib.parse.urlsplit(path).path
    if clean in done or not clean.startswith("/static/"):
        return
    done.add(clean)
    with urllib.request.urlopen(base + clean) as r:
        body = r.read()
    dest = os.path.join(bundle, clean.lstrip("/"))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as fh:
        fh.write(body)
    if clean.endswith(".css"):
        for ref in URL_IN_CSS.findall(body.decode("utf-8", "replace")):
            if not ref.startswith(("data:", "http", "#")):
                fetch(base, urllib.parse.urljoin(clean, ref), bundle, done)


def freeze(args):
    password = os.environ.get("LOOK_PASSWORD", "")
    os.makedirs(args.out, exist_ok=True)
    done, saved = set(), []
    with sync_playwright() as pw:
        browser = launch(pw, "chromium")
        for theme in THEMES:
            ctx_in, ctx_out = context(browser, theme), context(browser, theme)
            pin, pout = ctx_in.new_page(), ctx_out.new_page()
            sign_in(pin, args.base, args.login, password)
            for name, path, signed in PAGES:
                page = pin if signed else pout
                resp = page.goto(args.base + path, wait_until="networkidle", timeout=60000)
                settle(page)
                if not resp or resp.status != 200:
                    sys.exit(f"freeze: {path} answered {resp.status if resp else 'nothing'}")
                html = page.content()
                # Scripts are dropped: the copy is a picture of the page, and a script
                # that talks to the server would only fail on a static one.
                html = re.sub(r"<script\b.*?</script>", "", html, flags=re.S)
                for ref in re.findall(r"""(?:href|src)=["'](/static/[^"']+)["']""", html):
                    fetch(args.base, ref, args.out, done)
                for ref in re.findall(r"""url\(['"]?(/static/[^'")]+)""", html):
                    fetch(args.base, ref, args.out, done)
                fname = f"{theme}-{name}.html"
                with open(os.path.join(args.out, fname), "w", encoding="utf-8") as fh:
                    fh.write(html)
                saved.append({"theme": theme, "page": name, "file": fname})
            ctx_in.close()
            ctx_out.close()
        browser.close()
    with open(os.path.join(args.out, "pages.json"), "w") as fh:
        json.dump(saved, fh, indent=1)
    print(f"freeze: {len(saved)} pages and {len(done)} static files saved to {args.out}")


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def serve_shots(args):
    os.makedirs(args.out, exist_ok=True)
    bundle = os.path.abspath(args.bundle)

    def handler(*a, **k):
        return Quiet(*a, directory=bundle, **k)

    server = socketserver.TCPServer(("127.0.0.1", 0), handler)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with open(os.path.join(bundle, "pages.json")) as fh:
        pages = json.load(fh)
    records = []
    with sync_playwright() as pw:
        for bname in args.browsers.split(","):
            browser = launch(pw, bname)
            for p in pages:
                ctx = context(browser)
                page = ctx.new_page()
                resp = page.goto(f"{base}/{p['file']}", wait_until="networkidle", timeout=60000)
                settle(page)
                shot = f"{label_name(args.label, bname, p['theme'], p['page'])}.png"
                page.screenshot(path=os.path.join(args.out, shot))
                records.append(read(page, bname, p["theme"], p["page"], resp.status if resp else 0, shot))
                ctx.close()
            browser.close()
    server.shutdown()
    finish(records, args.out, args.label)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("shoot", "freeze"):
        sp = sub.add_parser(name)
        sp.add_argument("--base", required=True)
        sp.add_argument("--out", required=True)
        sp.add_argument("--login", required=True)
        sp.add_argument("--label", default="shots")
        sp.add_argument("--browsers", default="chromium,firefox")
        sp.add_argument("--size", default="1440x900", help="window WIDTHxHEIGHT, e.g. 390x844 for a phone")
    sp = sub.add_parser("serve-shots")
    sp.add_argument("--bundle", required=True)
    sp.add_argument("--out", required=True)
    sp.add_argument("--label", default="windows")
    sp.add_argument("--browsers", default="chromium,msedge,firefox")
    sp.add_argument("--size", default="1440x900", help="window WIDTHxHEIGHT, e.g. 390x844 for a phone")
    args = ap.parse_args()
    width, height = (int(n) for n in args.size.lower().split("x"))
    VIEW.update(width=width, height=height)
    {"shoot": shoot, "freeze": freeze, "serve-shots": serve_shots}[args.cmd](args)


if __name__ == "__main__":
    main()
