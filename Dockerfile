FROM python:3.12-slim

# Keep the system packages current. Docker reuses a cached apt-get step for as
# long as the lines above it are unchanged, so without these two files every
# rebuild kept the system packages of the first build, security fixes and all.
# Docker fetches both release files on every build and reruns the apt-get step
# only when one has changed: a Debian security release or point release.
# python:3.12-slim is Debian 13 (trixie); change the name if the base image moves.
ADD https://deb.debian.org/debian-security/dists/trixie-security/InRelease /var/lib/openh2o-apt/security-InRelease
ADD https://deb.debian.org/debian/dists/trixie/InRelease /var/lib/openh2o-apt/main-InRelease

# System dependencies, after upgrading what the base image already carries.
# gdal-bin brings the GDAL, GEOS and PROJ libraries that GeoDjango loads, and
# Django finds them in Debian's standard paths. No compiler and no -dev package is
# named here: nothing is built from source, and a running site has no use for them.
RUN apt-get update && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends \
    gdal-bin \
    curl \
    gosu \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies from the hash-locked lockfile. --require-hashes
# makes the build reproducible and tamper-evident: pip refuses any wheel whose
# hash is not pinned in requirements.lock, so a rebuild can never silently pull a
# newer or compromised release. --only-binary installs ready-built wheels only, so
# a package that would need a compiler fails this build and not the running site.
# Regenerate the lock after changing pyproject with:
#   uv pip compile pyproject.toml --extra dev --generate-hashes --universal \
#     --python-version 3.12 --no-emit-package ruff -o requirements.lock
COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes --only-binary :all: -r requirements.lock

# Download the Tailwind standalone binary — architecture-aware so the image
# builds NATIVELY on both amd64 servers and arm64 (Apple-silicon) dev machines.
# A hardcoded -x64 binary crashes with exit 133 (illegal instruction) on arm64;
# that failure aborts the build, leaves the PREVIOUS image serving, and `make
# test` then runs stale code and reports green against source that no longer
# exists. `uname -m` reflects the platform the build actually runs on,
# so no build arg is required. `curl -f` makes a failed download fail the build
# instead of silently saving an HTML error page as the "binary".
#
# The version is pinned and each binary's SHA-256 is checked, so the CSS changes
# only when this file does, and a replaced file on the download address fails the
# build instead of running in it. The sums are the release's own sha256sums.txt.
# To upgrade: set the version, take both linux sums from that release's
# sha256sums.txt, rebuild, and diff static/css/output.css. `--retry` rides out a
# short outage of the download address, which once failed every build for twelve
# minutes.
ARG TAILWIND_VERSION=v4.3.5
ARG TAILWIND_SHA256_X64=e47695cee3f0d90623a91f3939b08bdee610eb5ad99340adff9d4145b284d6cc
ARG TAILWIND_SHA256_ARM64=ffcd0d21dbd7c605dc12743ff0c0b47debc963c86b399674084c1c8f2c96ecad
RUN tw_arch="$(uname -m | sed -e 's/x86_64/x64/' -e 's/aarch64/arm64/')" \
    && case "$tw_arch" in \
         x64) tw_sum="$TAILWIND_SHA256_X64" ;; \
         arm64) tw_sum="$TAILWIND_SHA256_ARM64" ;; \
         *) echo "no Tailwind binary for $tw_arch" >&2; exit 1 ;; \
       esac \
    && curl -sfLO --retry 5 --retry-delay 10 --retry-all-errors \
         "https://github.com/tailwindlabs/tailwindcss/releases/download/$TAILWIND_VERSION/tailwindcss-linux-$tw_arch" \
    && echo "$tw_sum  tailwindcss-linux-$tw_arch" | sha256sum -c - \
    && mv "tailwindcss-linux-$tw_arch" tailwindcss \
    && chmod +x tailwindcss

# Copy project code
COPY . .

# Compile Tailwind CSS (standalone binary, no Node.js)
RUN ./tailwindcss -i static/css/input.css -o static/css/output.css --minify

# Build version stamp (git describe, passed at build time) — baked into the image
# so the running app can report exactly which commit it is. Defaults to "dev" for
# un-stamped local builds. See the Makefile `deploy` target and core.context_processors.app_version.
ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION

# Unprivileged runtime user. The image builds as root (apt, pip, collectstatic);
# the entrypoint drops to this user before exec-ing gunicorn so the request-serving
# process that touches untrusted uploads never runs as root. Own the writable dirs
# in the image so a FRESH named volume inherits app ownership (existing volumes are
# re-chowned at startup by the entrypoint).
RUN useradd --system --create-home --uid 1000 app \
    && mkdir -p /app/media /app/staticfiles /app/logs \
    && chown -R app:app /app/media /app/staticfiles /app/logs \
    && chmod +x /app/entrypoint.sh

EXPOSE 8000

# Liveness: 200 the moment gunicorn is serving. Caddy's readiness gate
# (depends_on: service_healthy) and any restart key off this, so a boot never
# forwards traffic to a not-yet-listening web container (no boot-time 502s).
# A new site's first start creates every table before gunicorn serves. That took about
# 130 s on a 2-processor computer, so the start period gives it 300 s. The 5-second
# start interval reports healthy soon after it is ready (Docker Engine 25 or later).
HEALTHCHECK --interval=15s --timeout=5s --start-period=300s --start-interval=5s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health/live/ || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
