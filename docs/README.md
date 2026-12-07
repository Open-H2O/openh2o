<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# docs/

This folder holds the guides for running and extending an OpenH2O site. For an
overview, start at the top of the repository: [README.md](../README.md) says what
OpenH2O is, [DEPLOY.md](../DEPLOY.md) how to run it and
[CONTRIBUTING.md](../CONTRIBUTING.md) how to change it.

| File | What it covers |
|---|---|
| [AI-OPERATOR-GUIDE.md](AI-OPERATOR-GUIDE.md) | Guides an AI agent from a computer with Docker installed to a running site that the organization's staff can sign in to and use, with its own records loaded. Start here if an agent is doing the installation. |
| [DATA-IMPORT.md](DATA-IMPORT.md) | How to load an organization's existing records |
| [DATA-STANDARDS.md](DATA-STANDARDS.md) | How each source's codes map to OpenH2O's kinds of measurement, and the `check_conformance` command that reports a kind of measurement without a UCUM unit. The mapping is also published as `crosswalk.csv`. |
| [water-budget-terms.md](water-budget-terms.md) | How each of OpenH2O's water quantities lines up with DWR's draft water-budget handbook and the C2VSimFG model's budget columns, and which quantities have no state term. |
| [INSTALL-WITHOUT-DOCKER.md](INSTALL-WITHOUT-DOCKER.md) | Installing OpenH2O directly on a computer, without Docker |
| [earth-engine-tier-setup.md](earth-engine-tier-setup.md) | Setting up the optional Google Earth Engine connection for satellite ET and rainfall |
| [ROADMAP.md](ROADMAP.md) | What is finished and what comes next |

The design rules for anyone changing the screens are in [DESIGN.md](../DESIGN.md),
with the colors and sizes in `static/css/tokens.css`. The rules for the words on screen are in
[WRITING.md](../WRITING.md).
