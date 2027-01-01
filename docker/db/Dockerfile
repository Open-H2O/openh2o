# PostgreSQL 16 with PostGIS, from PostgreSQL's own archive, which the base image
# already carries. Built here so that a rebuild brings in the newest PostgreSQL 16
# minor release instead of waiting for someone else to rebuild a published image.
# The major version stays at 16: another one cannot open an existing site's data.
FROM postgres:16-trixie

# Docker reuses a cached apt-get step for as long as the lines above it are
# unchanged, so without these three files a rebuild would keep the packages of the
# first build, security fixes and all (2027-01-01). Docker fetches the release
# files on every build and reruns the apt-get step only when one has changed.
ADD https://apt.postgresql.org/pub/repos/apt/dists/trixie-pgdg/InRelease /var/lib/openh2o-apt/pgdg-InRelease
ADD https://deb.debian.org/debian-security/dists/trixie-security/InRelease /var/lib/openh2o-apt/security-InRelease
ADD https://deb.debian.org/debian/dists/trixie/InRelease /var/lib/openh2o-apt/main-InRelease

# The upgrade moves PostgreSQL itself to the newest 16 release. No version is
# pinned, for the same reason. No init script: Django creates the PostGIS
# extension when it migrates.
RUN apt-get update && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
    postgresql-16-postgis-3 \
    postgresql-16-postgis-3-scripts \
    && rm -rf /var/lib/apt/lists/*
