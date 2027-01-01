# SPDX-License-Identifier: AGPL-3.0-or-later
"""The database image is built here, and every build that tests the site builds it.

The `db` service once named a published image. A site kept the PostgreSQL release
that image was first pulled with, security fixes and all, because a rebuild never
asked for a newer one (2027-01-01). `docker/db/Dockerfile` builds the image from
PostgreSQL's own base image and refreshes its packages, and three things keep it
that way: nothing goes back to a published PostGIS image, the Dockerfile rereads
its three package archives, and a script or workflow that builds `web` builds `db`
too. A scratch project keeps its `db` image between runs, so one that builds only
`web` tests an old database without saying so.

Comments are not read: a file may still say what the site used to run on.

Each check is one scanner, and each scanner has a control on a fixture string.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

PUBLISHED_IMAGE = "postgis/postgis"

ARCHIVES = (
    "https://apt.postgresql.org/pub/repos/apt/dists/trixie-pgdg/InRelease",
    "https://deb.debian.org/debian-security/dists/trixie-security/InRelease",
    "https://deb.debian.org/debian/dists/trixie/InRelease",
)

#: `docker compose build`, `$C build`, `$COMPOSE -p name build` or `dc build`, and
#: the rest of that command.
COMPOSE_BUILD = re.compile(
    r"(?:\bdocker\s+compose|\$\{?(?:C|COMPOSE)\}?|\$\(COMPOSE\)|\bdc)\b"
    r"[^\n;&|]*?\sbuild\b([^\n;&|#]*)"
)


def code_lines(text: str) -> str:
    """``text`` without its comment lines."""
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def names_the_published_image(text: str) -> bool:
    return PUBLISHED_IMAGE in code_lines(text)


def dockerfile_faults(text: str) -> list:
    """Each way ``text`` would let a rebuild keep old packages."""
    code = code_lines(text)
    before_apt = code.split("apt-get", 1)[0]
    faults = [
        f"{url} is not added before apt-get"
        for url in ARCHIVES
        if not re.search(rf"^ADD\s+{re.escape(url)}\s", before_apt, re.MULTILINE)
    ]
    if not re.search(r"apt-get\s+update\s*&&\s*apt-get\s+upgrade\s+-y", code):
        faults.append("apt-get does not update and then upgrade")
    if re.search(r"\bpostgresql[a-z0-9-]*=\S", code):
        faults.append("a PostgreSQL package is pinned to a version")
    return faults


def builds_web_without_db(text: str) -> list:
    """Every compose build command in ``text`` that names `web` and not `db`."""
    found = []
    for match in COMPOSE_BUILD.finditer(code_lines(text)):
        services = [word for word in match.group(1).split() if not word.startswith("-")]
        if "web" in services and "db" not in services:
            found.append(match.group(0).strip())
    return found


def files_that_run_compose() -> list:
    """The compose files, the Makefile, the scripts and the workflows."""
    found = [REPO_ROOT / "Makefile"]
    found += REPO_ROOT.glob("docker-compose*.yml")
    found += REPO_ROOT.glob("*.sh")
    found += (p for p in (REPO_ROOT / "scripts").rglob("*") if p.suffix in (".sh", ".py"))
    found += (REPO_ROOT / ".github" / "workflows").glob("*.yml")
    return sorted(found)


def test_the_db_service_is_built_from_this_repository():
    compose = (REPO_ROOT / "docker-compose.yml").read_text()
    db = compose.split("\n  db:\n", 1)[1].split("\n  web:\n", 1)[0]

    assert re.search(r"^    build: \./docker/db$", db, re.MULTILINE)
    assert not re.search(r"^    image:", db, re.MULTILINE)


def test_nothing_names_the_published_postgis_image():
    files = files_that_run_compose()
    assert REPO_ROOT / "docker-compose.yml" in files

    named = [
        str(path.relative_to(REPO_ROOT))
        for path in files
        if names_the_published_image(path.read_text())
    ]

    assert named == []


def test_the_database_image_refreshes_its_packages():
    dockerfile = REPO_ROOT / "docker" / "db" / "Dockerfile"

    assert dockerfile_faults(dockerfile.read_text()) == []


def test_every_build_of_web_builds_db():
    builds = 0
    short = {}
    for path in files_that_run_compose():
        text = path.read_text()
        builds += len(COMPOSE_BUILD.findall(code_lines(text)))
        if builds_web_without_db(text):
            short[str(path.relative_to(REPO_ROOT))] = builds_web_without_db(text)

    assert builds, "no compose build command was found, so this scans nothing"
    assert short == {}


# -- The controls -------------------------------------------------------------


def test_a_published_image_is_reported_and_a_comment_is_not():
    assert names_the_published_image("services:\n  db:\n    image: postgis/postgis:16-3.4\n")
    assert not names_the_published_image("# the postgis/postgis:16-3.4 image\n")


_GOOD_DB_DOCKERFILE = (
    "FROM postgres:16-trixie\n"
    + "".join(f"ADD {url} /var/lib/apt-release/\n" for url in ARCHIVES)
    + "RUN apt-get update && apt-get upgrade -y \\\n"
    + "    && apt-get install -y postgresql-16-postgis-3\n"
)


def test_a_database_image_that_keeps_old_packages_is_reported():
    assert dockerfile_faults(_GOOD_DB_DOCKERFILE) == []
    for url in ARCHIVES:
        without = _GOOD_DB_DOCKERFILE.replace(f"ADD {url} ", "# ")
        assert dockerfile_faults(without) == [f"{url} is not added before apt-get"]
    assert dockerfile_faults(
        _GOOD_DB_DOCKERFILE.replace(" && apt-get upgrade -y", "")
    ) == ["apt-get does not update and then upgrade"]
    assert dockerfile_faults(
        _GOOD_DB_DOCKERFILE.replace("postgis-3\n", "postgis-3 postgresql-16=16.16-1\n")
    ) == ["a PostgreSQL package is pinned to a version"]


def test_a_build_of_web_alone_is_reported():
    for command in (
        "docker compose build web",
        "$C build web",
        "  dc build -q web || exit 10",
        "APP_VERSION=x docker compose build -q web",
        '$COMPOSE -p "$project" build web',
    ):
        assert builds_web_without_db(command), command
    for command in (
        "docker compose build db web",
        "dc build -q db web || exit 10",
        "docker compose build",
        "docker compose up -d --build web",
        "# docker compose build web",
    ):
        assert builds_web_without_db(command) == [], command
