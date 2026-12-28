# Third-Party Notices

OpenH2O is licensed under AGPL-3.0-or-later.
It is built with open-source components that carry their own licenses. This file
acknowledges those components and points to their license texts, as several of
them require.

It is **not** a statement that any of this code is part of OpenH2O's own source.
These are independent libraries OpenH2O depends on. OpenH2O's first-party source
is licensed under AGPL-3.0-or-later; see `LICENSE` and `NOTICE`.

Licenses change between releases. The authoritative license for any component is
the one shipped in that component's own distribution. If you find an error or
omission here, please open an issue.

---

## Components with copyleft (LGPL) terms: attribution required

Three components in this section carry LGPL terms, and all three ship in the web
image, the image built from the repository `Dockerfile` (compose service `web`).

psycopg is two separate Python packages, `psycopg` 3.3.4 and `psycopg-binary`
3.3.4, each under `LGPL-3.0-only`. Both install from PyPI through
`requirements.lock` as the release wheels, unmodified, and Django imports them
at run time. The `psycopg-binary` wheel also carries its own copies of libpq
5.18, OpenSSL 3.5.4, and the Kerberos, com_err, OpenLDAP, Cyrus SASL, libcrypt,
keyutils, PCRE and SELinux libraries in `psycopg_binary.libs`. The x86-64
(amd64) and 64-bit ARM (arm64) wheels hold different versions of most of them.
The amd64 wheel holds PCRE 8.32, and the arm64 wheel holds PCRE2 10.32,
libxcrypt 4.1.1 and a second OpenSSL, 1.1.1k. Neither the wheel nor these
notices list the licenses of these libraries.

GEOS 3.13.1-1 is the Debian package `libgeos-dev`, which pulls in
`libgeos-c1t64` and `libgeos3.13.1`. Its Debian copyright file lists LGPL-2.1+
for the library, with Expat, Apache-2.0 or BSL-1.0, and zlib for bundled parts.
GeoDjango loads the unmodified library `libgeos_c` dynamically at run time, and
OpenH2O's source does not contain GEOS code.

The image holds the whole Debian package `gettext` 0.23.1-2. Its tools, `msgfmt`
among them, and gettext's own libraries for them are under GPL-3+. Of its LGPL-2.1+
libintl, the package holds only `preloadable_libintl.so`; the `gettext-base`
package adds the Java libintl, `libintl.jar`, and the shell functions
`gettext.sh`, under the same license. The repository has no `.po` file and no
`compilemessages` call, and Django reads catalogues through Python's own gettext
module.

The source of each component is available from its project, at the URL in the
LGPL table below. The source of GEOS and gettext is also in the Debian package
archive at `deb.debian.org`.

OpenH2O's own source is in the image as the repository copied into `/app`. The
same source is public at https://github.com/Open-H2O/openh2o. Its `LICENSE` file
holds OpenH2O's license text, and its `NOTICE` file holds the copyright line and
the network-use (section 13) paragraph.

These notices record which license each component carries and how it is loaded.
They do not settle what a license requires of a given user.

| Component | Role | License | Project | License text |
|-----------|------|---------|---------|--------------|
| **psycopg** (psycopg 3, `[binary]`) | PostgreSQL database adapter | **LGPL-3.0-only** | https://github.com/psycopg/psycopg | https://www.gnu.org/licenses/lgpl-3.0.html |
| **GEOS** (`libgeos`) | Geometry engine used by GeoDjango/PostGIS | **LGPL-2.1-or-later** | https://libgeos.org/ | https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html |
| **GNU gettext** (`libintl` runtime) | Message translation runtime | **LGPL-2.1-or-later** | https://www.gnu.org/software/gettext/ | https://www.gnu.org/licenses/old-licenses/lgpl-2.1.html |

> The web image installs nine packages from the Debian 13 (trixie) archive at
> `deb.debian.org`:
>
> - `gdal-bin` and `libgdal-dev` (GDAL 3.10.3+dfsg-1)
> - `libgeos-dev` (GEOS 3.13.1-1)
> - `libproj-dev` (PROJ 9.6.0-1)
> - `gettext` (0.23.1-2)
> - `gcc`, `python3-dev`, `curl` and `gosu`
>
> These versions are the ones in the web image checked on 2026-12-08. A later
> build can carry newer ones after Debian publishes a security or point release.
> The image has one build stage, so `gcc` and `python3-dev` ship in it.
> GeoDjango in the web image uses the GEOS, GDAL and PROJ libraries. The source
> of each package is available from its project and from the Debian archive.
>
> PostGIS is not in the web image. It runs in a separate image,
> `postgis/postgis:16-3.4` (compose service `db`), which is pulled from a
> registry and never built from this repository. The web image reaches it over a
> network connection to host `db` port 5432, set by `DATABASE_URL`. The database
> image's two main components are:
>
> - PostgreSQL 16.4, package `postgresql-16` 16.4-1.pgdg110+2. The PostgreSQL
>   license covers the main files; the regex files add a regex license and Tcl.
> - PostGIS 3.4.3, package `postgresql-16-postgis-3` 3.4.3+dfsg-2.pgdg110+1.
>   GPL-2+ covers the main files, and the package's copyright file lists other
>   licenses for some parts.
>
> PostGIS in that image uses its own copies of GEOS and PROJ, separate from the
> web image's. These notices do not list the licenses of those copies. The
> source of PostgreSQL and PostGIS is available from each project. The scripts
> that build the image are in the `docker-postgis` repository, under an MIT
> permission notice, copyright Docker PostGIS Authors.

---

## Permissively licensed components

Most components in this section are under MIT (Expat), MIT-CMU, BSD-2-Clause,
BSD-3-Clause or Apache-2.0. These licenses ask that the copyright and license
notice be kept when the component is redistributed. "The Docker image" in the
headings below is the web image.

### Python dependencies (shipped in the Docker image)

The web image holds 57 Python packages:

- the 56 pins in `requirements.lock` that install on Linux (the lock's
  `colorama` and `tzdata` are for Windows only)
- `pip` 25.0.1, which comes with the base image

The lock includes the test packages `pytest`, `pytest-django`, `pytest-xdist`,
`factory_boy` and `Faker`, so they ship in the web image too.

| Component | License |
|---|---|
| asgiref 3.11.1 | BSD-3-Clause |
| certifi 2026.10.18 | MPL-2.0 |
| cffi 2.0.0 | MIT |
| charset-normalizer 3.4.7 | MIT |
| cryptography 50.0.2 | Apache-2.0 OR BSD-3-Clause |
| defusedxml 0.7.1 | PSF-2.0 |
| Django 5.2.20 | BSD-3-Clause |
| django-allauth 65.23.0 | MIT |
| django-environ 0.14.0 | MIT |
| django-extensions 4.1 | MIT |
| django-htmx 1.27.0 | MIT |
| django-pghistory 3.9.2 | BSD-3-Clause |
| django-pgtrigger 4.17.0 | BSD-3-Clause |
| earthengine-api 1.7.33 | Apache-2.0 |
| et_xmlfile 2.0.0 | MIT |
| execnet 2.1.2 | MIT |
| factory_boy 3.3.3 | MIT |
| Faker 40.28.1 | MIT |
| google-api-core 2.31.0 | Apache-2.0 |
| google-api-python-client 2.198.0 | Apache-2.0 |
| google-auth 2.55.1 | Apache-2.0 |
| google-auth-httplib2 0.4.0 | Apache-2.0 |
| google-cloud-core 2.6.0 | Apache-2.0 |
| google-cloud-storage 3.12.0 | Apache-2.0 |
| google-crc32c 1.8.0 | Apache-2.0 |
| google-resumable-media 2.10.0 | Apache-2.0 |
| googleapis-common-protos 1.75.0 | Apache-2.0 |
| gunicorn 26.0.0 | MIT |
| httplib2 0.32.0 | MIT |
| idna 3.18 | BSD-3-Clause |
| iniconfig 2.3.0 | MIT |
| oauthlib 4.0.1 | BSD-3-Clause |
| openpyxl 3.1.5 | MIT |
| packaging 26.2 | Apache-2.0 OR BSD-2-Clause |
| pillow 13.0.0 | MIT-CMU |
| pip 25.0.1 | MIT |
| pluggy 1.6.0 | MIT |
| proto-plus 1.28.0 | Apache-2.0 |
| protobuf 7.35.1 | BSD-3-Clause |
| psycopg 3.3.4 | LGPL-3.0-only |
| psycopg-binary 3.3.4 | LGPL-3.0-only |
| pyasn1 0.6.5 | BSD-2-Clause |
| pyasn1_modules 0.4.2 | BSD-2-Clause |
| pycparser 3.0 | BSD-3-Clause |
| Pygments 2.20.0 | BSD-2-Clause |
| PyJWT 2.14.0 | MIT |
| pyparsing 3.3.2 | MIT |
| pytest 9.1.1 | MIT |
| pytest-django 4.12.0 | BSD-3-Clause |
| pytest-xdist 3.8.0 | MIT |
| requests 2.34.2 | Apache-2.0 |
| sentry-sdk 2.75.0 | MIT |
| sqlparse 0.6.1 | BSD-3-Clause |
| typing_extensions 4.16.0 | PSF-2.0 |
| uritemplate 4.2.0 | BSD-3-Clause OR Apache-2.0 |
| urllib3 2.8.0 | MIT |
| whitenoise 6.12.0 | MIT |

`psycopg` and `psycopg-binary` are the LGPL component described above. Two
packages are under licenses other than the lead's: `certifi` (MPL-2.0) and
`typing_extensions` (PSF-2.0).

The `pillow` wheel bundles its own copies of FreeType (FTL), libjpeg (IJG,
BSD-3-Clause), libtiff, libwebp, libpng, HarfBuzz and other libraries in
`pillow.libs`. These notices do not list each one's license, and the wheel's
SBOM, `pillow-13.0.0.cdx.json`, lists some of them. The SBOM also lists FriBiDi
(LGPL-2.1-or-later) and libimagequant (GPL-3.0-or-later) as optional parts;
neither is in the image.

The `google-crc32c` wheel bundles `libcrc32c`. These notices do not list its
license.

### System libraries and build tools (in the Docker image)

| Component | License |
|---|---|
| GDAL 3.10.3+dfsg-1 | Expat (MIT) for most files; many other licenses for parts, GPL-3+ with the Bison exception and LGPL-2+ among them |
| PROJ 9.6.0-1 | Expat (MIT) and Apache-2.0 among others |
| GEOS 3.13.1-1 | LGPL-2.1+; Expat, Apache-2.0 or BSL-1.0, zlib for bundled parts |
| gettext 0.23.1-2 | GPL-3+ for the tools and their libraries; LGPL-2.1+ for libintl and gettext.sh; FDL-1.2+ or GPL-2+ for the documentation |
| curl 8.14.1-2+deb13u7 | curl license; other licenses for parts |
| gosu 1.17-3+b4 | Apache-2.0 |
| gcc | Not listed |
| python3-dev | Not listed |
| Tailwind CSS standalone v4.3.5 | MIT |

`libgdal-dev`, `libproj-dev` and `libgeos-dev` install the library packages
`libgdal36`, `libproj25` and `libgeos-c1t64`. Each Debian package's license text
is in its copyright file in the web image:

- GDAL: `/usr/share/doc/libgdal36/copyright`
- PROJ: `/usr/share/doc/libproj25/copyright`
- GEOS: `/usr/share/doc/libgeos-c1t64/copyright`
- gettext: `/usr/share/doc/gettext/copyright`
- curl: `/usr/share/doc/curl/copyright`
- gosu: `/usr/share/doc/gosu/copyright`

GEOS and gettext are the LGPL components described above. Several packages in
this table carry licenses beyond the lead's for some of their files, and each
copyright file lists them. The GDAL library also loads libraries this table does
not name, among them Poppler (GPL-2 or GPL-3; one test file Apache-2.0),
FreeXL (MPL-1.1, GPL-2+ or LGPL-2.1+) and SpatiaLite (the same choice for most
files, with GPL-2+ code compiled into the library); their
copyright files are under `/usr/share/doc/` in the web image.

The standalone `tailwindcss` binary v4.3.5 compiles `static/css/output.css` at
build and stays in the image at `/app/tailwindcss`. The image does not contain
Node.js. Tailwind's MIT license, copyright Tailwind Labs, is at
https://raw.githubusercontent.com/tailwindlabs/tailwindcss/v4.3.5/LICENSE.

These notices do not itemise the rest of the web image. That rest is the Debian
13 base of `python:3.12-slim` (Debian 13 with CPython 3.12), the base image's
own license notices, and every package apt pulls in for the nine named ones.

### Fonts served by OpenH2O (held in the repository)

Inter is the site's one typeface. OpenH2O serves it from `static/fonts/`, so a
visitor's browser asks no other host for a font. Inter is licensed under the SIL
Open Font License 1.1, which is outside the lead's licenses; copyright The Inter
Project Authors (https://github.com/rsms/inter). The license text is
`static/fonts/OFL.txt`, copied unmodified from the 4.1 release.

| File | What it is | Version | SHA-256 |
|---|---|---|---|
| `static/fonts/InterVariable.woff2` | the full variable font (every character, weights 100 to 900), from the `Inter-4.1.zip` asset of release v4.1 at https://github.com/rsms/inter/releases/tag/v4.1, unmodified | 4.001 (git 9221beed3) | `693b77d4f32ee9b8bfc995589b5fad5e99adf2832738661f5402f9978429a8e3` |
| `static/fonts/Inter-latin-variable.woff2` | a latin-only subset of Inter (230 characters) prepared for the design mock-ups and used here as received; pages fetch it first | 4.001 (git 66647c0bb) | `dd8a4575be9806105ac3decd02805cd2782fe7c05abb02c582316bc436ce03ae` |

A browser fetches the full file only when a page holds a character outside the
latin file's range. OpenH2O does not modify either file. The copyright line in
`static/fonts/OFL.txt` does not name a Reserved Font Name.

### Images pulled from a registry (not built from this repository)

| Component | License |
|---|---|
| PostgreSQL 16.4 | PostgreSQL license |
| PostGIS 3.4.3 | GPL-2+ for main files |
| Caddy 2, the version the `caddy:2-alpine` tag names when pulled | Apache-2.0 |

PostgreSQL and PostGIS run in the `postgis/postgis:16-3.4` image, described in
the note under the LGPL table. Their licenses, the PostgreSQL license and
GPL-2+, are outside the lead's licenses.

Caddy is the web server in front of OpenH2O. It runs in the `caddy:2-alpine`
image (compose service `caddy`). Its license text is at
https://raw.githubusercontent.com/caddyserver/caddy/master/LICENSE. These
notices do not itemise the Alpine packages in that image.

### Loaded from a CDN at runtime (not redistributed by OpenH2O)

The visitor's browser fetches these scripts, stylesheets and fonts from a third
party's server when a page opens; the web image does not hold a copy. OpenH2O
credits them here as a courtesy.

| Component | License |
|---|---|
| HTMX 2.0.4 (unpkg) | Zero-Clause BSD |
| MapLibre GL JS 4.7.1 (unpkg) | BSD-3-Clause |
| Chart.js 4 (jsDelivr) | MIT |

HTMX 2.0.4 loads from `https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js` on
every page built on `base.html`. Its license, Zero-Clause BSD, is outside the
lead's licenses. The text is at https://unpkg.com/htmx.org@2.0.4/LICENSE.

MapLibre GL JS 4.7.1 loads `maplibre-gl.css` and `maplibre-gl.js` from
`https://unpkg.com/maplibre-gl@4.7.1/dist/`. Its license file, copyright
MapLibre contributors, with notices for code MapLibre includes, is at
https://unpkg.com/maplibre-gl@4.7.1/LICENSE.txt.

Chart.js loads from `https://cdn.jsdelivr.net/npm/chart.js@4` on the station
detail page. Its license, copyright Chart.js Contributors, is at
https://cdn.jsdelivr.net/npm/chart.js@4/LICENSE.md.

An optional analytics script is off by default. It loads only when the site sets
both `UMAMI_WEBSITE_ID` and `UMAMI_SCRIPT_URL`, and the license is that of the
script the site chooses.

The light map is OpenFreeMap's Positron style, which is a fork of the OpenMapTiles
Positron GL style, recolored here and shown over the same `tiles.openfreemap.org`
tiles as the dark map. Its layers are copied into `static/js/map-core.js` with the
three road-shield layers left out. The style is derived from CartoDB Basemaps,
designed by Stamen and Paul Norman for CartoDB Inc. and licensed CC BY 3.0. Its code
is BSD-3-Clause, copyright 2024 MapTiler.com and OpenMapTiles contributors and 2015
CartoDB Inc. Its design is CC BY 4.0, which asks that the style's credit be
reasonably accessible from the map and that maps drawn from the OpenMapTiles schema
credit OpenMapTiles (https://openmaptiles.org/) and the OpenStreetMap contributors
(https://www.openstreetmap.org/copyright). The license text is at
https://github.com/openmaptiles/positron-gl-style/blob/master/LICENSE.md and
OpenFreeMap's own license page, which lists the same terms, is at
https://github.com/hyperknot/openfreemap/blob/main/LICENSE.md. Noto Sans, the font
the labels use, is under the SIL Open Font License 1.1.

Map tiles and imagery from `tiles.openfreemap.org` and `server.arcgisonline.com`
are data the browser fetches, not software. These notices do not cover their
terms.

