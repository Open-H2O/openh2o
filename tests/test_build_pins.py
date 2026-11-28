# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the image build and the push download is pinned, so a build or a push gives the same
answer every time and a release elsewhere cannot change it.

The Tailwind binary was fetched from the release address "latest": a short outage of that address
failed every build at once, and a new Tailwind release would have changed the compiled CSS with no
commit here. The pre-push hook lints at the ruff version the lint job pins, so the two cannot
disagree about a file."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _tailwind_step():
    text = re.sub(r"\\\n", " ", (ROOT / "Dockerfile").read_text())
    return next(line for line in text.splitlines() if "tailwindcss-linux-" in line and "curl" in line)


def _dockerfile_args():
    return dict(re.findall(r"^ARG (TAILWIND_\w+)=(\S+)$", (ROOT / "Dockerfile").read_text(), re.M))


def test_the_tailwind_download_names_a_version_not_latest():
    step = _tailwind_step()
    assert "/latest/" not in step
    assert "/releases/download/$TAILWIND_VERSION/" in step
    assert re.fullmatch(r"v\d+\.\d+\.\d+", _dockerfile_args()["TAILWIND_VERSION"])


def test_each_tailwind_binary_is_checked_against_its_sha256():
    args = _dockerfile_args()
    for name in ("TAILWIND_SHA256_X64", "TAILWIND_SHA256_ARM64"):
        assert re.fullmatch(r"[0-9a-f]{64}", args[name]), name
    step = _tailwind_step()
    assert "sha256sum -c" in step
    assert "$TAILWIND_SHA256_X64" in step and "$TAILWIND_SHA256_ARM64" in step


def test_the_pre_push_hook_lints_at_the_ruff_version_the_lint_job_pins():
    workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text()
    pins = re.findall(r"pip install ruff==([0-9.]+)", workflow)
    assert len(pins) == 1, pins
    hook = (ROOT / "scripts" / "git-hooks" / "pre-push").read_text()
    # The hook reads the pin from the workflow's install line, never a copy of its own.
    assert ".github/workflows/tests.yml" in hook
    assert "pip install ruff==" in hook
    assert "$ruff_cmd check" in hook
    assert not re.search(r"ruff@?=?=?\d+\.\d+", hook), "the hook names a ruff version of its own"
