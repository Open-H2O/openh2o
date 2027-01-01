# SPDX-License-Identifier: AGPL-3.0-or-later
"""Security fixes stay in: the lockfile never goes back below a fixed version.

A security update is a change to ``requirements.lock``, and a lock regenerated on
an older branch, or a merge that keeps the older side of the lock, would quietly
put a fixed hole back. This test reads the lock itself, not the installed
packages, so it fails on the file a commit would ship.

``FLOORS`` lists each package with the lowest version that carries its fixes.
Raise a floor when a newer security release is locked; never lower one. To
remove a package from the lock, remove its floor in the same commit and say why.

The image's system packages are kept current the same way: the Dockerfile
fetches Debian's release files before its ``apt-get`` step, so a new Debian
security or point release rebuilds that step, and ``apt-get upgrade`` installs
it. Without that, every build reused the system packages of the first build.

The Dockerfile also installs no compiler and no ``-dev`` package. A site never
builds code while it runs, and those packages bring security alerts of their own,
such as the kernel headers'. ``pip`` takes ready-built wheels only, so a locked
package that would need a compiler fails the build.
"""
import re
from pathlib import Path

from packaging.version import Version

ROOT = Path(__file__).resolve().parent.parent

FLOORS = {
    # 2026-11-26: Django's GeoDjango remote code execution fix (5.2.17) and later 5.2 releases.
    # 2026-12-17: CVE-2026-132092 (critical), fixed in 5.2.20.
    "django": "5.2.20",
    "cryptography": "50.0.2",
    "pyasn1": "0.6.5",
    "sqlparse": "0.6.1",
    "urllib3": "2.8.0",
    # 2026-11-06 security pins.
    "pillow": "13.0.0",
    "certifi": "2026.10.18",
    # 2026-12-01: oauthlib's token-grant client_id and device-code fixes (4.0.0, 4.0.1),
    # which need django-allauth 65.19.6 or later; 65.23.0 also parses a provider's
    # email-verified claim strictly (65.22.1), which matters with email authentication on.
    "oauthlib": "4.0.1",
    # 2027-01-01: PyJWT's CVE-2026-101918 and CVE-2026-102275 (fixed in 2.15.0;
    # 2.15.1 repairs the padding that release rejected), and allauth's account
    # takeover and rate-limit fixes of 65.23.1 to 65.23.4.
    "pyjwt": "2.15.1",
    "django-allauth": "65.23.4",
}

PIN = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)", re.M)


def _norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def _locked():
    text = (ROOT / "requirements.lock").read_text()
    return {_norm(n): v for n, v in PIN.findall(text)}


def test_every_floor_is_in_the_lock():
    locked = _locked()
    missing = sorted(n for n in FLOORS if _norm(n) not in locked)
    assert not missing, f"requirements.lock no longer pins {missing}; remove the floor only with a reason"


def test_no_locked_version_is_below_its_floor():
    locked = _locked()
    below = {
        n: f"{locked[_norm(n)]} < {floor}"
        for n, floor in FLOORS.items()
        if _norm(n) in locked and Version(locked[_norm(n)]) < Version(floor)
    }
    assert not below, f"requirements.lock went back below a security fix: {below}"


def test_pyproject_django_floor_matches():
    text = (ROOT / "pyproject.toml").read_text()
    m = re.search(r'"Django>=([0-9.]+)', text)
    assert m, "pyproject.toml has no Django lower bound"
    assert Version(m.group(1)) >= Version(FLOORS["django"]), (
        f"pyproject.toml allows Django {m.group(1)}, below the security floor {FLOORS['django']}"
    )


def test_dockerfile_refreshes_system_packages():
    text = (ROOT / "Dockerfile").read_text()
    head, sep, _ = text.partition("apt-get install")
    assert sep, "the Dockerfile has no apt-get install step"
    assert re.search(r"^ADD https://deb\.debian\.org/debian-security/dists/\S+/InRelease ", head, re.M), (
        "the Dockerfile must fetch Debian's security release file before apt-get, or a rebuild reuses old packages"
    )
    assert "apt-get upgrade" in head, "the Dockerfile's apt step must run apt-get upgrade before installing"


#: Packages that put a compiler or a build tool in the image. Any name ending
#: in ``-dev`` counts as well.
BUILD_TOOLS = re.compile(
    r"^(gcc|g\+\+|cpp|clang|make|build-essential)(-[0-9.]+)?$|-dev$"
)


def _build_tool_findings(dockerfile_text):
    """What in this Dockerfile installs a build tool or lets pip compile."""
    commands = re.sub(r"^\s*#.*\n", "", dockerfile_text, flags=re.M).replace("\\\n", " ")
    apt = re.findall(r"apt-get\s+install\s+([^&;|\n]*)", commands)
    pip = re.findall(r"pip3?\s+install\s+([^&;|\n]*)", commands)
    findings = [
        word for block in apt for word in block.split() if BUILD_TOOLS.search(word.split("=")[0])
    ]
    findings += [
        f"pip install without --only-binary :all: ({args.strip()})"
        for args in pip
        if not re.search(r"--only-binary[ =]:all:", args)
    ]
    if not apt or not pip:
        findings.append("no apt-get install or no pip install step was read")
    return findings


def test_the_dockerfile_installs_no_compiler_and_only_wheels():
    assert _build_tool_findings((ROOT / "Dockerfile").read_text()) == []


def test_a_compiler_a_dev_package_and_a_source_build_are_reported():
    bad = (
        "RUN apt-get update \\\n"
        "    && apt-get install -y --no-install-recommends \\\n"
        "    gdal-bin \\\n"
        "    libgdal-dev \\\n"
        "    gcc \\\n"
        "    && rm -rf /var/lib/apt/lists/*\n"
        "RUN pip install --require-hashes -r requirements.lock\n"
    )
    assert _build_tool_findings(bad) == [
        "libgdal-dev",
        "gcc",
        "pip install without --only-binary :all: (--require-hashes -r requirements.lock)",
    ]
