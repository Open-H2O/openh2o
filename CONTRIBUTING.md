<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Contributing to OpenH2O

Report a bug or suggest an idea with the Bug report or Feature or idea form under Issues. Ask questions in GitHub Discussions. Report a security problem privately, through Report a vulnerability on the Security tab, and never in a public issue; [SECURITY.md](SECURITY.md) explains how.

Follow [DEPLOY.md](DEPLOY.md) to install a site; it gives every command for Docker. Set up a working copy to change the code, as "Getting set up" below describes. [ARCHITECTURE.md](ARCHITECTURE.md) names the files to read for each part of the system.

A pull request is licensed under AGPL-3.0-or-later when you submit it, as the next section explains. `tests.yml` checks a pull request with `ruff check` at the pinned version, the color-literal check, the git-only script tests and the test suite, except tests marked `release` or `network`. On `main` it also applies the rules in "Commit messages" below and starts the release check early. `clean-install.yml` checks that the migrations match the models and that a fresh install with only the reference lists does not hold demonstration data. A second job runs `seed_merced` offline and checks the invented data it loads against a list of real agency, district, farm and owner names.

## License of contributions

OpenH2O is licensed under AGPL-3.0-or-later ([LICENSE](LICENSE)). By submitting a contribution, you agree to license it under the same terms.

If you run a modified copy that users interact with over a network, section 13 of the AGPL ([NOTICE](NOTICE)) requires you to offer them its corresponding source. The site offers its source through links in the page footer and on the About page, so point both at your published source:

- **Footer:** set `SOURCE_CODE_URL` in `.env` to an http:// or https:// address. Unset, it points at this repository.
- **About page:** its links follow the same setting.

In the code you contribute, begin each new Python or shell file with `# SPDX-License-Identifier: AGPL-3.0-or-later`, after any `#!` line. New Markdown files carry it as `<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->`.

## Getting set up

These steps give you a working copy for changing the code, on a computer with git, make, Docker Compose and python3. To try OpenH2O without changing it, follow the quick start in [README.md](README.md#quick-start-single-computer) instead.

```bash
git clone https://github.com/Open-H2O/openh2o.git
cd openh2o
cp .env.example .env
# In .env, set SECRET_KEY to any random string
# and set DJANGO_SETTINGS_MODULE=config.settings.local (the development settings)
make hooks
make dev-up
docker compose exec web python manage.py seed_data
docker compose exec web python manage.py load_demonstration
docker compose exec web python manage.py createsuperuser
make test
```

`make hooks` installs a commit-message check and a pre-push check. Run it again if either hook file changes.

`make dev-up` starts the stack with `docker-compose.dev.yml`. The web container then runs the code in your working folder and applies the database migrations each time it starts. Saving a Python file restarts the web workers without a rebuild. A CSS change does not show until you run `make dev-css` and then `docker compose restart web`.

`seed_data` loads the reference data. `load_demonstration` loads the demonstration that openh2o.com shows, from files in the repository. `createsuperuser` creates an account to sign in with.

`make test` runs the test suite with the development settings and every module on. It leaves out the slow tests marked for releases.

Once your copy runs, read [ARCHITECTURE.md](ARCHITECTURE.md) next. It names the files to read for each part of the system.

## Ground rules

A change meets these rules before it goes into a pull request. `make hooks` installs the commit-message and pre-push hooks that check several of these rules.

- **A change with logic in it comes with a test.** A model method, a view, a data adapter or a report generator comes with a test in `tests/`. `make test` runs all of `tests/` except the slow tests marked `release`, which `make test-release` runs. `make test T=<file or test>` runs one file or one test. Before a pull request, `make test` and `ruff check .` both pass.
- **Rewrite the golden test files only for an intended change to the page.** These test files, under `tests/golden`, hold the expected HTML of the sidebar and of the dashboard's main area. `make golden-update T=<file>` rewrites the golden files of the tests named.
- **The code passes `ruff check`.** Before the pre-push hook looks for `Test-Change:` lines, it runs `ruff check` at the version pinned in `.github/workflows/tests.yml`, through `uvx` when that version is not installed. The hook refuses a push with lint errors. If the computer has neither that ruff nor `uvx`, the hook skips the lint with a notice and leaves the check to the lint job on GitHub.
- **A commit message is written for the public change log.** The commit list on GitHub is OpenH2O's change log. A message starts with a type prefix such as `feat:` or `fix:` and says what changed and why. Full dates (2026-12-03), versions, commit hashes, file and test names, and this repository's own issue and pull request numbers (#123) are allowed. A commit message leaves out people's names and any issue, plan, phase or decision number from outside the repository, such as `ISS-` and a number, "Phase" and a number of two or more digits, a plan number such as `12-03`, "ruling" and a number, `ISSUES.md`, `STATE.md` or `RESUME.md`, a name with `-PLAN`, `-SUMMARY` or a similar planning word, or a review row such as `R-123`. The shared patterns refuse one first name, so list other names and words to refuse in `.git/info/commit-words`, one a line; that file is never committed. The commit-message hook refuses such a line and prints the line and the reason. On each push to `main`, the tests workflow checks the pushed commits, other than merges, against the same patterns.
- **A changed old test needs a `Test-Change:` line.** The Deploy checks workflow, `deploy-checks.yml`, runs the tests of the commit openh2o.com now runs, read from its page footer, against the new code before each release of openh2o.com. A failing old test refuses the release unless a commit between the two carries `Test-Change: <test file or folder>: <reason>`, naming that test file or a folder it sits under. The pre-push hook lists the test files that need a line and stops the push until a commit adds them. The push goes on with a notice if the hook cannot read the site's commit and has none saved, or if this repository lacks that commit.
- **A fix's test should fail before the fix.** The release check runs each fix commit's tests on the commit before it. When they already pass there, the check warns that the test may not test the fix, and the release goes on. A commit that carries `Fix-Test: <commit>: <reason>` silences the warning. The pre-push hook does not refuse a push over a missing `Fix-Test:` line. Instead, for a fix commit that changes an old test, the hook prints a possible line as a notice.
- **Wording on screens and in the public guides passes its tests.** Read each failure message. `tests/test_domain_vocabulary.py` fails when a screen gains a definition of a listed water term. `tests/test_writing_shapes.py` fails when a screen file or a public guide gains a sentence shape listed in `scripts/writing_shapes.py`. `tests/test_wording_tests_need_approval.py` fails when a new test checks only exact sentences. The new test passes this check if it is marked as approved default wording or as not wording a person reads. To change approved wording, update the test that checks that wording in the same commit.
- **Data model and adapter changes pass the standards check.** After such a change, run `python manage.py check_conformance`. In the development stack, run the command through `docker compose exec web`. `check_conformance` exits 1 when a kind of measurement lacks a UCUM unit or a source code in the mapping lacks a kind, and it also lists, without failing, the kinds that lack a USGS parameter code and a count of meter readings, sensor measurements and water measurements with no kind assigned. See [docs/DATA-STANDARDS.md](docs/DATA-STANDARDS.md).
- **The stack keeps its limits.** The stack has no Node.js build step, no background job queue such as Celery and no Redis, and it runs one organization per site. [ARCHITECTURE.md](ARCHITECTURE.md) gives the reasons under "The stack and its limits".
- **Interface work uses Public Sans and the design tokens.** Fonts and colors come from `static/css/tokens.css`, with no new fonts or one-off colors.

## Adding a data adapter

To add an adapter for a new outside source, follow these steps in order.

1. In `datasync/adapters/`, write a module with a class that extends `BaseAdapter` (`datasync/adapters/base.py`), sets `source_code` to the source's code and implements `fetch`, `parse`, `validate` and `discover_stations`. `BaseAdapter.sync` runs the first three, then stages and publishes the records.
2. End the module with `register_adapter("<source code>", <AdapterClass>)` and import it in `datasync/adapters/__init__.py`. The import adds the adapter to the registry that `get_adapter` reads.
3. Define a `PARAMETER_MAP` that gives each of the source's parameter codes its name and unit. Then add the source code and its module to the list in `get_all_parameter_maps` in `datasync/adapters/registry.py`. A test fails if a registered adapter has no `PARAMETER_MAP`. Only the registered `openet` and `openet_gee` adapters may go without one.
4. In `CODE_TO_KEY` in `standards/management/commands/seed_observed_properties.py`, map each of those parameter codes to one of OpenH2O's measured quantities. Add any missing quantity to `OBSERVED_PROPERTIES` first. `tests/test_standards_registry.py` fails if a parameter code is unmapped or its quantity is not on that list.
5. Add the source to `DATA_SOURCES` in `datasync/management/commands/seed_data_sources.py` with its code, name, address, auth type, sync interval and description; the sync times themselves are set in `crontab.txt`. `sync_source` refuses a source code until `seed_data_sources` has created its row.

Also check the following:

- **Keys.** If the source needs a key, override `missing_required_credential`, as the CIMIS and NOAA adapters do. A sync without the key is then skipped with a sentence that explains why.
- **Mock data.** Add `datasync/fixtures/<source code>.json` with the adapter. A sync with mock data reads that file.
- **Several daily statistics.** Among the validated records in one sync that share a station, parameter code, statistic and time, OpenH2O keeps only the first. Some sources publish more than one daily statistic for a parameter code, such as minimum, maximum and mean. For those sources, give each parsed record its `statistic_id`, as `datasync/adapters/usgs.py` does.

## Reporting bugs and ideas

- **A bug or an idea:** open a GitHub issue with the Bug report or Feature or idea form (blank issues are turned off). For a bug, include the build version from the site footer or the commit you deployed.
- **A question ("how do I…"):** ask in GitHub Discussions, so the answer stays searchable.
- **A number that looks wrong on your own site:** report it through the site's in-app feedback form (described below) or to whoever runs the site.
- **A security problem:** report it privately through GitHub's advisory form, as [SECURITY.md](SECURITY.md) describes, never in a public issue.

The in-app feedback form is off by default. A site's operator turns it on with `FEEDBACK_ENABLED=True`, and its "Send feedback" link then appears in the sidebar. A report records a category (Bug, Idea, Question, Data looks wrong), a message, an optional name and email, and the page address, plus any screenshots, the signed-in user, the IP address and browser diagnostics. Reports are stored in that site's own database, so they go to the site's operator, not to this repository. `FEEDBACK_ENDPOINT` can also forward them elsewhere.
