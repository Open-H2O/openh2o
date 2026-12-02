<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Contributing to OpenH2O

Bug reports, fixes and new data adapters are all welcome.

## License of contributions

OpenH2O is licensed under **AGPL-3.0-or-later**, and by submitting a contribution you agree to license it under the same terms. If you run a modified version as a network service, the AGPL requires you to offer its source to your users. Point the in-app "Source code" link at your published source (see [NOTICE](NOTICE)).

## Getting set up

```bash
git clone https://github.com/Open-H2O/openh2o.git
cd openh2o
cp .env.example .env        # set SECRET_KEY, and DJANGO_SETTINGS_MODULE=config.settings.local for dev
docker compose up -d --build
docker compose exec web python manage.py migrate
docker compose exec web python manage.py seed_data
make test                   # confirm a green baseline
```

[ARCHITECTURE.md](ARCHITECTURE.md) explains how the code fits together, and [DEPLOY.md](DEPLOY.md) covers production deployment. [CLAUDE.md](CLAUDE.md) is the file AI coding tools read.

## Ground rules

- **Add tests.** Anything with logic needs a test in [tests/](tests/): a model method, a view, a data adapter or a report generator. The tests use pytest and factory_boy.
- **Keep the standards check passing.** If you change the data model or an adapter, run `python manage.py check_conformance` and update the crosswalk if it reports a gap (see [docs/DATA-STANDARDS.md](docs/DATA-STANDARDS.md)).
- **Keep to the stack's limits.** OpenH2O has no Node.js build step, does not use Celery or Redis, and serves one organization per site. The reasons are under "Limits of the stack" in [ARCHITECTURE.md](ARCHITECTURE.md).
- **Use the design tokens.** Interface work uses the one typeface and the tokens in `static/css/tokens.css`. Do not add new fonts or one-off colors.
- **Give every new source file the SPDX header:** `# SPDX-License-Identifier: AGPL-3.0-or-later`.

## Commit messages

Commit messages make up the public change log. After a type prefix such as `feat:` or `fix:`, say what changed and why. Leave out people's names and any outside issue, plan, phase or decision numbers. Older commits keep them because history is not rewritten; don't copy them. Dates, hashes, file and test names and this repository's issues and pull requests (`#123`) are fine.

```
fix: report generator drops the last day of a date range

The end date was treated as exclusive. It is now included.
```

Run `make hooks` once after cloning. It installs two hooks.

The **pre-push** hook runs ruff on your working folder at the version the tests workflow pins. When neither that ruff nor `uvx` is installed, it prints a notice and skips the lint. It does not run any tests.

The release check runs three checks on GitHub before a release to openh2o.com:

1. The live release's tests, except those marked network or release, run against the new code. A `Test-Change: <test file or folder>: <reason>` line naming a failing old test's file excuses the failure, whether or not that file changed.
2. Each commit whose subject says fix and that changes both a test and code must have a test that fails on the commit before it. A `Fix-Test: <commit>: <reason>` line excuses one that does not; the check's log prints the line to add.
3. The new code's long tests marked release run.

Give each `Test-Change:` and `Fix-Test:` line a plain reason.

## Running the tests

### Before a pull request

Run `make test` and `ruff check .` before you open a pull request.

`make test` runs the tests in `tests/` except those marked release, under the local settings, because the production settings refuse an empty `ALLOWED_HOSTS` and a database password that is empty, `openh2o`, `postgres`, `password` or `changeme`.

### Running one test without rebuilding the image

`make dev-up` starts the stack with `docker-compose.dev.yml`, so the web container runs the code in your folder: a saved Python file restarts the workers, and `make dev-css` compiles the CSS. The deploy scripts do not read `docker-compose.dev.yml`, so it changes nothing on a deployed site.

`make test T=tests/test_example.py` runs one file or one test, with or without `make dev-up`.

`make golden-update T=tests/test_nav_golden.py` rewrites the golden files of the tests you name. Golden files are the files under `tests/golden/` that hold the expected rendered HTML of the sidebar and of the dashboard's main area. Run it only when a change to the page is intended.

Without `make dev-up`, `make test` first checks that the running image holds your current Python, template and data files, and `make golden-update` copies `tests/golden` out of the container to your folder.

### When a wording test fails

Read its failure message first. Several tests guard the words on screens, including these three:

- `tests/test_domain_vocabulary.py` fails when a screen gains a water explanation in one of the shapes it looks for. Screens explain the software; they never explain the water.
- `tests/test_writing_shapes.py` fails when a screen file or a public guide gains one of the sentence shapes listed in `scripts/writing_shapes.py`. The public guides include README.md, CONTRIBUTING.md, SECURITY.md and the guides in `docs/`.
- `tests/test_wording_tests_need_approval.py` fails when a new test checks only exact sentences.

A test that checks approved wording carries the comment `# Default wording, approved by the maintainer on YYYY-MM-DD. To change the wording, update this test in the same commit.` Change the wording and the test together, because the test fails until it matches the new words.

## Adding a data adapter

1. Put the adapter's module in `datasync/adapters/` and import it in `datasync/adapters/__init__.py`. The module registers its adapter when it is imported, so that import is what registers it. The OpenET field-list adapter in `openet_fields.py` is the exception: it does not call `register_adapter`, and `get_openet_adapter()` chooses it by the `OPENET_MODE` setting.
2. If the adapter reports named measurements, define a `PARAMETER_MAP` and add the source to the list in `datasync/adapters/registry.py`, where the crosswalk and its test find it; the OpenET adapters do not report named measurements, so they skip this step.
3. Map the source's own codes to OpenH2O's measured quantities in the `CODE_TO_KEY` table in `standards/management/commands/seed_observed_properties.py`, which keeps the crosswalk and the conformance check complete. A test checks that every adapter code maps to an observed property.
4. If the source publishes more than one daily statistic for a code, give each parsed record its `statistic_id`, as `datasync/adapters/usgs.py` does.

## Reporting bugs and ideas

**Open a GitHub issue** with what you expected, what happened and, for a bug, the steps to reproduce it. A GitHub issue is the way to reach the maintainer.

Report a security problem privately, as [SECURITY.md](SECURITY.md) describes, not in a public issue.
