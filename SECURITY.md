<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Security Policy

## Reporting a vulnerability

Please report a security problem privately, never in a public GitHub issue. Open this repository's Security tab and choose Report a vulnerability. That opens a form that starts a confidential thread with the maintainer. The issue chooser also links the form, at github.com/Open-H2O/openh2o/security/advisories/new.

The maintainer aims to reply within a few days.

## Scope

Each organization runs its own copy of OpenH2O, so a problem lies either in the code every copy shares or in one site's own setup. The first is in scope: the code in this repository and the settings it ships, including:

- sign-in and sign-up, which stays closed while `ACCESS_CONTROL_ENFORCED` is on, as it is by default;
- access control for administrators, operators and viewers, and records shown to the wrong people;
- injection;
- the adapters in `datasync/adapters/` that fetch data from outside services;
- the production settings, such as the start-up checks, HSTS, the HTTPS redirect and secure cookies.

A weak `.env` file, an open database port or another flaw in one site's own setup is for whoever runs that site to fix.

## Supported versions

Security fixes are made on `main`, and the supported version is a recent `main`. Every push to `main` runs a clean-install check and the test suite, less its release and network tests, on GitHub.

Most of the tags `v1.0` to `v3.1` mark the end of a named development milestone, such as "v1.10 Consumptive-Use Accounting Core". `make upgrade` moves a site to the newest commit of its branch, not to a tag.

A site that holds an organization's records moves to a recent `main` with `make upgrade`. The command checks for local edits the new version would change, backs up the database and uploaded files, moves the code to the newest commit, rebuilds and runs the health checks. A failed backup, code update, rebuild or health check stops the upgrade, as does finding such edits. See section 11 of [DEPLOY.md](DEPLOY.md).

Run `make upgrade` at least once a month, even when OpenH2O itself has not changed. Each upgrade brings in the fixes published for PostgreSQL, PostGIS and the Debian system packages in the website and database containers. A site that is not upgraded keeps the database program it was built with. Fixes to OpenH2O and to the Python packages it uses come with OpenH2O's own new versions. `make upgrade` does not update the server's own operating system, Docker, the Python in the website container or Caddy's image.

The footer of a site built through `make` or `make upgrade`, openh2o.com's included, shows which commit the site was built from, in the form `git describe` gives. It begins with the most recent tag before that commit, which is not always the latest tag. If the commit is past that tag, the footer adds the number of commits since the tag and the commit itself. On December 3, 2026, openh2o.com showed `v3.1-163-gf7c256bf`: tag v3.1, 163 commits later, commit f7c256bf.
