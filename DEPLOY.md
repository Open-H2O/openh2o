<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Deploying OpenH2O

<!-- defines: docker -->
This guide gives every command for installing OpenH2O with Docker, from a fresh
server to a site the organization uses every day. It is written for an AI agent or
a person who has never used OpenH2O. The
[AI operator guide](docs/AI-OPERATOR-GUIDE.md) says what to ask the organization and
in what order to do the work. This guide is the reference for each step.

---

## 1. Server requirements

<!-- defines: docker_compose --><!-- defines: sudo --><!-- defines: reverse_proxy --><!-- defines: cron -->
OpenH2O runs as three *containers*: the website, the database and Caddy.

- A container is a package that holds one part of a program plus everything that part
  needs, so it runs the same way on any computer. Docker is the software that builds
  and runs containers; OpenH2O's three are `db`, `web` and `caddy`, set out in
  `docker-compose.yml`.
- Caddy receives web traffic and handles the encryption (section 4).
- Docker Compose comes with Docker. It starts, stops and rebuilds the three
  containers together from one file, `docker-compose.yml`, and every command in this
  guide that begins `docker compose` runs it.
- A command that begins `sudo` runs with administrator rights. Installing software
  on the server needs those rights.
- `apt-get` is the program that installs software on Ubuntu. <!-- defines: apt_get -->

| Requirement | Minimum |
|-------------|---------|
| Operating system | Ubuntu 22.04 or newer (the commands here are written for 24.04) |
| Memory | 2 GB (4 GB recommended) |
| Disk | 10 GB free |
| Docker Engine | 24 or newer |
| Docker Compose | version 2 |
| Git | any recent version |
| make | any recent version (`sudo apt-get install -y make`) |
| cron | any recent version (`sudo apt-get install -y cron`). Cron is the standard Linux scheduler, and section 11 installs OpenH2O's jobs in it |
| Domain name | Needed only when people outside the office network must reach the site. Phase 2 of the [AI operator guide](docs/AI-OPERATOR-GUIDE.md) explains the choice. |

A *terminal* is the window where you type a command for the computer <!-- defines: terminal -->
to run. Type each command in this guide into a terminal.

Check that Docker is installed:

```bash
docker --version
# Expected: Docker version 24.x or newer

docker compose version
# Expected: Docker Compose version v2.x
```

If Docker is not installed, install it and add your account to the `docker` group:

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
```

The second command takes effect at your next sign-in. Linux reads your groups only
when you sign in, so a `docker` command in the same terminal still fails with
`permission denied`. Sign out and sign in again. Until you do, put
`sudo` in front of each `docker` command.

Then confirm that Docker can run a container:

```bash
docker run hello-world
```

If the command fails with a message about "cgroup" or "bpf", the server's provider
is blocking containers. The provider sets that limit outside the server, so no
change to Docker on the server can lift it. Ask the provider
to allow containers, or install OpenH2O without Docker by following
[docs/INSTALL-WITHOUT-DOCKER.md](docs/INSTALL-WITHOUT-DOCKER.md). Follow that guide
too when the organization prefers not to install Docker.

---

<!-- defines: repository -->
## 2. Clone the repository

OpenH2O's code is kept in a *repository* on GitHub. A repository is a folder of the
program's files together with the history of every change to them. *Cloning* the
repository copies that folder onto the server. Clone it into your home folder:

```bash
cd ~
git clone https://github.com/Open-H2O/openh2o.git
cd openh2o
pwd
```

`pwd` prints the folder's full path, such as `/home/operator/openh2o`. Note it,
because the upgrade steps in section 11 start with `cd` into this folder.

---

## 3. Environment configuration

<!-- defines: env_file -->
OpenH2O reads its settings from a `.env` file, a plain text file with one
`NAME=value` line for each setting. Each installation has its own `.env` file, which
holds that site's settings and passwords. Git is set to ignore the file, so the
passwords stay out of the published code. Start from the example file:

```bash
cp .env.example .env
```

<!-- defines: secret_key -->
The site signs its sign-in cookies with a value called `SECRET_KEY`. Generate one,
and generate a database password:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(50))"   # SECRET_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # POSTGRES_PASSWORD
```

Edit `.env` and set these values before the first start:

```bash
SECRET_KEY=<paste-generated-key-here>
POSTGRES_PASSWORD=<choose-a-strong-password>
DJANGO_SETTINGS_MODULE=config.settings.production
```

The example file sets `POSTGRES_PASSWORD=openh2o`, and the production settings
refuse to start with that password. The database stores its password when it is
first created, so set `POSTGRES_PASSWORD` before the first start. Changing the value
in `.env` later does not change the password the database already holds. Docker
Compose writes the password into the address the website uses to reach the
database, so a password containing `@`, `:`, `/` or `#` breaks that connection. The
second command above generates a password without those characters. The example
file already sets `DJANGO_SETTINGS_MODULE` to `config.settings.production`. Leave
that line as it is.

<!-- defines: allowed_hosts --><!-- defines: localhost -->
Then set `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`. `ALLOWED_HOSTS` lists the
addresses the site answers at, and OpenH2O refuses a request made to any other
address. `CSRF_TRUSTED_ORIGINS` lists the `https://` addresses from which OpenH2O
accepts a submitted form, such as the sign-in form. What goes in them depends on who
needs to reach the site. Section 4 and Phase 2 of the AI operator guide ask the same
question.

For a site that people reach from the internet at a domain:

```bash
ALLOWED_HOSTS=your-domain.com
CSRF_TRUSTED_ORIGINS=https://your-domain.com
```

A site on this computer only, or on the office network, has no domain, so
`CSRF_TRUSTED_ORIGINS` stays empty. `localhost` and `127.0.0.1` are two names for the
address a computer uses for itself, and no other computer can reach that address.
Put the computer's address on the office network in `ALLOWED_HOSTS`. The command
`hostname -I` prints the address on a Linux computer. Set the office router to give
this computer the same address every time. Every request fails if the address changes
and `ALLOWED_HOSTS` still holds the old address.

```bash
# only this computer
ALLOWED_HOSTS=localhost,127.0.0.1
CSRF_TRUSTED_ORIGINS=

# or, on the office network, the computer's address on that network
ALLOWED_HOSTS=192.168.1.40
CSRF_TRUSTED_ORIGINS=
```

The production settings always add `127.0.0.1` and `localhost` to `ALLOWED_HOSTS`,
so commands run on the server itself can reach the site.

Section 12 lists each setting the website reads and its default. Scheduled jobs
(section 11) covers the settings only the scheduled jobs read, such as `OPENH2O_NTFY_URL`.

---

<!-- defines: tls_https -->
## 4. Caddy and HTTPS

Caddy is a *reverse proxy*: a program that receives the traffic arriving
from outside and passes it to the website behind it. Its settings are in the file
named `Caddyfile`. Some organizations already run a proxy of their own in front of
their servers. In that case the organization's proxy passes traffic to Caddy, and
Caddy passes it to OpenH2O.

*HTTPS* is the encrypted connection a browser marks with a
padlock. It depends on a *certificate*, a file that proves the address belongs to this
site. Leave the `Caddyfile` as shipped: Caddy takes its address from the setting
`OPENH2O_SITE_ADDRESS` in `.env`. What to set depends on who needs to reach the site:

| Who needs to reach the site | What to set | Follow |
|---|---|---|
| Only this computer, or the office network | Leave `OPENH2O_SITE_ADDRESS` unset | **Branch A** |
| The public internet, and this server obtains its own certificate | Set `OPENH2O_SITE_ADDRESS` to your bare domain | **Branch B** |
| The public internet, and something in front of the server handles the encryption | Leave `OPENH2O_SITE_ADDRESS` unset | **Branch C** |

Phase 2 of the [AI operator guide](docs/AI-OPERATOR-GUIDE.md) asks the same question.
Take `OPENH2O_SITE_ADDRESS` from this section and the other `.env` settings from
Phase 2.

Note: the `Caddyfile` examples below are shortened to what Caddy serves once the address is
set. The shipped file also holds two access logs (section 11 reads them), a security
header, a caching rule for the styling and scripts, the header that tells OpenH2O a
request arrived over HTTPS, retry timings for the first moments after a restart, and a
page to show while the site is down. Keep the shipped file; an example put in its place
drops every one of these.

<!-- branch: no-public-access -->

### Branch A: Only this computer, or the office network

Leave `OPENH2O_SITE_ADDRESS` unset in `.env`, so Caddy answers at any
address. There is no domain to name and no certificate to obtain. You reach the site at `http://localhost`, or at the computer's address on
the office network.

Then set these four settings in `.env`:

```bash
SECURE_SSL_REDIRECT=False
SESSION_COOKIE_SECURE=False
CSRF_COOKIE_SECURE=False
OPENH2O_FORWARDED_PROTO=http
```

The production settings require HTTPS. The first three lines turn that requirement off
for this branch. The line `OPENH2O_FORWARDED_PROTO=http` makes Caddy pass each request
to OpenH2O as plain HTTP. Every sign-in over `http://` fails with a 403 error until
`.env` holds all four lines. Pages that do not need a sign-in still load.
Phase 2, step 3 of the [AI operator guide](docs/AI-OPERATOR-GUIDE.md) gives the same
settings. Keep `DEBUG` off, keep `ALLOWED_HOSTS` set to the site's own address and keep
the strong database password.

<!-- defines: port -->
Warning: these settings do not narrow who can reach the computer. A *port* is a numbered
entry point on a computer for one kind of network traffic. Port 80 carries plain web
traffic, which a browser uses for an `http://` address with no port number. Port 443
carries encrypted web traffic. As shipped, `docker-compose.yml` opens both ports
on every network the computer is connected to, so anything that can reach the
computer can reach the site.

For a site on this computer only, change the two lines in `docker-compose.yml` from
`80:80` and `443:443` to `127.0.0.1:80:80` and `127.0.0.1:443:443`, and run
`docker compose up -d`. Then, from a second computer on the same network, run
`curl -I http://` followed by this computer's network address, and confirm that the
connection is refused. For a site on the office
network, leave both lines as they are, and tell the organization that anyone on that
network can reach the site.

<!-- branch: own-certificate -->

### Branch B: Public internet, and this server obtains its own certificate

Set `OPENH2O_SITE_ADDRESS` in `.env` to your bare domain, without `http://` or
`https://` in front:

```bash
OPENH2O_SITE_ADDRESS=your-domain.com
```

When the domain is written bare, Caddy obtains a free certificate for it on its own.
Caddy reads the setting when its container starts, so run `docker compose up -d` after
a change. Caddy then serves a site like this one:

```caddy
your-domain.com {
    encode gzip

    handle /static/* {
        root * /srv
        file_server
    }

    handle {
        reverse_proxy web:8000
    }
}
```

<!-- defines: dns -->
Before you start the containers, make sure of two things.

1. **The domain's A record points at this server's public address.** DNS is the
   internet's directory. It matches a domain name to the numeric address of a
   computer. An *A record* is the DNS entry that holds that numeric address, and you
   edit it at the company where the domain was bought. The certificate's issuer
   checks that the name leads to this server before it issues a certificate, so the
   A record has to be in place first.
2. **Ports 80 and 443 are open to the internet.** The site is served on port 443. The
   issuer's check can arrive on either port, so open both. With port 80 closed,
   anyone who types the address without `https://` reaches nothing.

Keep `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE` on for
this branch. They are on by default.

No test in this project runs this branch from start to finish. The steps follow
Caddy's own documentation. If something fails on this branch, please report it at
github.com/Open-H2O/openh2o/issues.

<!-- branch: upstream-terminator -->

### Branch C: Public internet, and something in front of the server handles the encryption

This branch is for a tunnel service, the organization's own proxy or a load
balancer: anything that receives the encrypted traffic, decrypts it and sends plain
traffic on to this server.

Leave `OPENH2O_SITE_ADDRESS` unset. Caddy then uses `:80`. It answers at any address
over plain HTTP, serves the site's styling and images itself, and passes every other
request to OpenH2O. OpenH2O's production settings accept a request only for a name in
`ALLOWED_HOSTS` in `.env`, or for `localhost` or `127.0.0.1`, which they add. A request
for the site's own name reaches the site when that name is in `ALLOWED_HOSTS`. Django
refuses a request for any other name with a 400 error (Bad Request).

Do not set a bare domain on this branch. Caddy would request a certificate for the bare
domain. The service in front of the server still sends plain traffic, so the requests
loop until they fail.

<!-- defines: x_forwarded_proto -->
Keep the `header_up X-Forwarded-Proto` line in the `Caddyfile` that comes with
OpenH2O. The line makes Caddy add a header to each request it passes on. Leave
`OPENH2O_FORWARDED_PROTO` unset so that the header says `https`. The
`X-Forwarded-Proto` header tells OpenH2O that the visitor's connection was encrypted,
and OpenH2O's production settings trust it.
Without the header, OpenH2O sees plain traffic and redirects every request to HTTPS,
so the requests loop.

Keep `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE` on for
this branch.

---

## 5. Build and start

```bash
docker compose up -d --build
```

The three containers start one after another. The database has to report healthy before
the website container starts. The website container then gathers the styling and images, runs the
migrations that create or update the database tables <!-- defines: migrations -->
(section 6), creates a cache table, and creates the administrator account if `.env` asks
for one (section 7). It then reports healthy, and Caddy starts. A first build takes a few minutes. Check
with:

```bash
docker compose ps
```

Once all three are up, `db` and `web` show `Up (healthy)`, and `caddy` shows `Up`,
because the compose file does not give Caddy a health check.

On a new site the `web` container creates every database table before it reports
healthy. Creating the tables can take several minutes on a small computer. During that
time `docker compose ps` shows `web` as `health: starting`. If `docker compose up`
stops with a message that the `web` container is unhealthy, read
`docker compose logs web`. A log that still shows tables being created means the start
has not finished. Wait until `docker compose ps` shows `web` as `Up (healthy)`. Then
run `docker compose up -d` again to start Caddy.

---

## 6. Run migrations

<!-- defines: migrations -->
The *migrations* create or update the database tables to match this version of
OpenH2O. The website container runs them each time it starts, so after section 5 the
tables are already in place. You can run them by hand at any time:

```bash
docker compose exec web python manage.py migrate
```

When the tables are up to date, the command reports that there are no migrations to
apply.

---

<!-- defines: superuser -->
## 7. Create superuser

The first account is a *superuser*. A superuser can do everything in OpenH2O,
including adding the other staff accounts. It is an OpenH2O account and is separate
from any login to the server, and nobody can sign in until it exists. The Users page
calls it a *host administrator*. A host administrator is an administrator who can
also use the administration site at `/admin/`. You choose its password yourself,
because the account does not exist until you create it. Generate a strong one:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(18))"
```

Give the password to the organization through its password manager, or hand it over
in person. Do not send it in a chat message.

Create the account in one of two ways.

Set `DJANGO_SUPERUSER_EMAIL` and `DJANGO_SUPERUSER_PASSWORD` in `.env`, then run
`docker compose up -d`. When the website container starts on a site without an active
host administrator, such as at the first start or after the database is wiped, it
creates the account from those two settings. If an account already uses that email
address, it creates nothing and says so in the website's log; set a different
`DJANGO_SUPERUSER_EMAIL`. While the site has an active host administrator, the container
does not change any account, so a password changed on the site stays changed.

After you first sign in, change the password on your profile page. The password in
`.env` then stops working. Keep both lines in `.env` anyway, so a wiped site gets the
account back at its next start.

Or create the account at a prompt:

```bash
docker compose exec web python manage.py createsuperuser
```

Answer the prompts for a username, an email address and a password.

Give the account an email address that someone reads. The **Forgot password?** link
on the sign-in page sends its reset link to that address. If the address is an
invented one, such as an `admin@` address nobody reads, the link reaches no one. To
change the address later, another host administrator clicks **Change email** beside
the account on the Users page (`/users/`). The button changes the person's sign-in
address in every place OpenH2O keeps it. Then read *Email and password reset* in
section 11. The site sends reset links only after its email settings are in place.

On a site with only one host administrator, change the address on the server:

```bash
docker compose exec web python manage.py change_email jane@example.com jane.doe@example.org
```

A site is safer with two host administrators. Each can change the other's email
address or set a temporary password for the other. If one person leaves, the site
still has a host administrator. To make someone a host administrator, choose **Host
administrator** as their role on the Users page.

If the only host administrator forgets the password on a site that does not send email,
set a new password on the server:

```bash
docker compose exec web python manage.py changepassword jane@example.com
```

Use the account's username. The username is the email address unless the account
was given a different one.

---

<!-- defines: seed_data -->
## 8. Seed reference data

*Seeding* a database means loading a starting set of records into it. This section
loads the reference lists every site needs. Section 9 loads the demonstration data.

```bash
docker compose exec web python manage.py seed_data
```

`seed_data` runs these commands in this order. `seed_observed_properties` always runs.
Each of the others belongs to a module of OpenH2O that a site can switch off (section
12). On a site without that module, `seed_data` skips the command and says so.

- `seed_observed_properties` (the standards crosswalk, which maps each data source's
  own parameter codes to a standard list of measured properties. `check_conformance`
  checks the data against it.)
- `seed_water_types` (Groundwater, Surface Water, Recycled Water and others)
- `seed_well_types` (Production, Monitoring, Injection, Observation, Domestic)
- `seed_data_sources` (CDEC, USGS, OpenET, CIMIS, CNRFC, DWR, NOAA, and Entered by hand, the source for stations whose readings a person types)
- `seed_drinking` (the federal maximum contaminant levels for the drinking-water
  module)
- `seed_water_right_types` (Appropriative, Pre-1914, Riparian and others)
- `seed_report_templates` (the report formats. Reporting is off by default, and this
  command is skipped while it is off.)

To run one of them on its own:

```bash
docker compose exec web python manage.py seed_water_types
```

Running `seed_data` a second time resets or rewrites three of the lists it writes: the data sources, the federal drinking-water limits and the measured properties. Each data source goes back to its seeded on or off setting, with OpenET and CNRFC off and every other source on, CIMIS included, so a source you switched off by hand comes back on and needs switching off again; the sources' other details are left alone. Each drinking-water limit's value and unit are rewritten and its end date cleared, and each measured property's name, USGS code, WQX name and unit are rewritten, along with each source code's mapping to a property. The rerun does not create duplicates, because each seed command looks a row up before writing it. Water types, well types, water-right types, report templates and analyte names that already exist are kept as they are.

---

## 9. Load the demonstration dataset (optional)

The demonstration dataset loads public records for the Merced Subbasin in the San
Joaquin Valley (Bulletin 118 basin 5-022.04, 800.9 square miles) beside made-up water
accounting. The accounting does not describe a real water district, and, on a site
with no settings yet, the load names the site Halvern Valley GSA. The site's page
/about/demonstration-data/ lists each public record and its publisher.

```bash
docker compose exec web python manage.py load_demonstration
```

`load_demonstration` needs every module OpenH2O runs by default, all but reporting, so
leave `OPENH2O_MODULES` unset or set it to `all` (section 12). The command loads the
reference lists, the basin's boundary, streams and canals, management zones, water
rights and points of diversion, selected parcels, cropland, recharge basins, monitoring
stations with their readings, and two water years of ledger activity, one finalized and
one open. Every outside input ships with OpenH2O, so the load downloads nothing. It runs
as one transaction: a load that fails saves nothing.

The load refuses to start, and changes nothing, on a site that already holds records of
its own or has switched off a module the demonstration needs. It reports what it found.

An administrator can also load it from Settings > Setup Wizard > Demonstration data. The
page starts the load as its own process and refreshes until the load ends. To remove the
demonstration, run:

```bash
docker compose exec web python manage.py remove_demonstration
```

or press Remove the demonstration data on the Demonstration data page, which first lists
how many records of each kind it deletes and how many of them people added since the
load. The removal deletes every record the site holds except the users, the Site health
records and the feedback reports, and sets the reference lists back to what `seed_data`
wrote. While the site still carries the demonstration's name, its settings came from the
load, so the removal deletes them, changed or not. Otherwise it keeps the settings and
turns Demonstration mode off. `make demo` runs the load and `make remove-demo` the
removal. Each writes a Site health record of what it did and deletes its own changes
from Change history.

The demonstration's water rights, deliveries, use areas and ledger activity are all
seeded. Its consumptive use figures come from satellite evapotranspiration (ET) data:
`load_demonstration` loads the stored ET data and the default calculation plan, then
calculates both water years, so the figures are ready when the load ends. For the site's
own records, set an OpenET key (section 11) and run `sync_openet_parcels` as Phase 4 of
the AI operator guide shows.

The demonstration uses the monitoring stations in OpenH2O's own list,
`data/merced/stations.json`, and [data/merced/README.md](data/merced/README.md) gives
their counts. The ones switched on carry the date each last published a reading. For
the organization's own area, turn on that area's stations as Phase 4 of the AI operator
guide describes.

### Loading it again

<!-- defines: idempotent -->
Under the development settings a second run of `seed_merced` is idempotent, ending with
the same result as the first: it deletes and recreates the demonstration's water rights,
points of diversion, use areas and wells, and changes made to them by hand are lost. It
stops under the production settings at its operations step, the step that rebuilds the
use area and well outlines, with a message naming `--allow-prod-clobber`. Rebuild the
demonstration by removing it, then loading it again with `load_demonstration`.

### The calculation plan

The nightly calculation, `run_accounting`, runs `run_calculations` month by month. Both
need an active calculation plan, and `seed_data` does not create one. On a site
without the demonstration, create the plan with the command below, or sign in as an
administrator and press Load the default calculation plan on the Methodology Settings
page (`/accounting/methodology/`):

```bash
docker compose exec web python manage.py seed_calculation_plan
```

If a plan is in place but there is no ET
data yet, `run_calculations` skips every use area and reports that it has no ET
data. Removing the demonstration also removes its calculation plan.

### Checking the organization's own records

The organization's own records come in through the Setup Wizard (section 11) and
the imports in [docs/DATA-IMPORT.md](docs/DATA-IMPORT.md). Once they are loaded,
run OpenH2O's two checks over them:

```bash
docker compose exec web python manage.py check_conformance
docker compose exec web python manage.py run_health_checks
```

`check_conformance` reports whether every kind of measurement in the database maps
to a known property with a unit. `run_health_checks` checks the database, the disk,
the certificate, the migrations and whether the data sources are current. Section 11
covers both.

---

## 10. Verify deployment

Run the checks at the address the organization will use: `http://localhost` or the
computer's office-network address on Branch A, and `https://your-domain.com` on
Branch B and Branch C. A site that answers only on the server itself looks the same
from the server as a site that works.

**A response through Caddy:**

```bash
curl -s -o /dev/null -w '%{http_code}' http://localhost
# Expected: 200 or 302
```

This check works on Branch A and Branch C: in both, Caddy answers on port 80 at any
address. On Branch B, `OPENH2O_SITE_ADDRESS` names one domain, so Caddy refuses a
request made to `localhost`. On Branch B, run this check and the health API check below
against the domain instead, over `https://`.

<!-- defines: postgis -->
**PostGIS:** PostgreSQL is the database that stores every record the site
shows. PostGIS is its extension for maps, boundaries and locations. Check that
PostGIS is installed:

```bash
docker compose exec db psql -U openh2o -d openh2o -c "SELECT PostGIS_Version();"
# Expected: a version string beginning 3.7
```

**The health API:**

```bash
docker compose exec web python manage.py run_health_checks
curl -s http://localhost/health/api/ | python3 -m json.tool
# Expected: "status" is "healthy" or "degraded"
```

The API reports `healthy`, `degraded` or `unhealthy`. It reports `unknown` until the
health checks have run once, which is why the first command runs them.

**The Site health page:** open `/health/` in a browser, at the address above.

**The administration site:** open `/admin/` at the same address and sign in as the
superuser.

**Sign-in without a browser:** on Branch B and Branch C, `CSRF_COOKIE_SECURE` stays
on, so a sign-in sent over plain `http://` returns 403. On Branch A the setting is
off, so a plain `http://` sign-in can succeed. Phase 2 of the
[AI operator guide](docs/AI-OPERATOR-GUIDE.md) gives a sign-in check that works on
every branch, under "To check sign-in without a browser".

**The website's log:**

```bash
docker compose logs web --tail=50
# Look for gunicorn listening at http://0.0.0.0:8000, and no tracebacks or errors
```

**The name the site's emails go out under:** every email the site sends starts its
subject line with the site's name. The site's emails use the organization's name. The
command `set_organization` sets the organization's name. The site's address comes from
`ALLOWED_HOSTS`. OpenH2O saves the address when the migrations run. The migrations
replace a saved address only when it is the placeholder `example.com`. It also replaces
a saved `localhost`, `127.0.0.1` or `::1` once `ALLOWED_HOSTS` names a public host, so a
site first set up on its own computer takes its domain when it moves. It never changes a
saved public address. Set the organization's name after the superuser exists. Check what
it saved:

```bash
docker compose exec web python manage.py shell -c "from django.contrib.sites.models import Site; s = Site.objects.get_current(); print(s.name, '|', s.domain)"
```

The command should print the organization's name and the site's web address.
`docker compose exec web python manage.py check` also reports a missing name or address,
with the warning code `openh2o.W002`. If the name is missing, run `set_organization`
with the organization's name. A site reached only at `localhost` takes `localhost` as
its address. `manage.py check` stops reporting `openh2o.W002` once `set_organization`
has set the organization's name. A site on the office network takes the computer's
address on that network.

**Who can reach the site:** the checks above show that the site answers. They do not
show who can reach it. A site can work correctly and still be open to the whole
internet. Check which network addresses can reach ports 80 and 443. A plain Ubuntu
server usually has `ufw`, and other Linux computers have `firewalld` or `iptables`.
On a rented server, the controlling rule is often in the provider's control panel,
under a name such as "security group", "cloud firewall" or "networking". Check
whichever the server has. With `ufw`:

```bash
sudo ufw status verbose
```

Warning: Docker writes its own firewall rules for the ports in `docker-compose.yml`, and
those rules take effect ahead of `ufw`. A `ufw` rule that blocks port 80 therefore
does not block the site. To keep the site on this computer only, change the port
lines in `docker-compose.yml` as Branch A describes, and test from a second
computer.

Compare the answer with the branch you chose in section 4:

| Section 4 branch | Who should reach the site | A wrong answer |
|---|---|---|
| **Branch A** (`no-public-access`) | This computer only, or the office network only | Someone outside the office can open the site |
| **Branch B** (`own-certificate`) | The whole internet, on ports 443 and 80 | Nothing outside reaches the server on either port, so no certificate is issued and the site never comes up |
| **Branch C** (`upstream-terminator`) | Only the service in front of the server | The whole internet reaches port 80 directly and goes around that service |

Fix any wrong answer before you hand the site over. On Branch C, if the server
answers at its own address as well as through the service in front, anyone can go
around that service. `ALLOWED_HOSTS` does not stop them, because a visitor's own
request names the address it is sent to. Close the ports to everything except the
service in front.

---

## 11. Setting up and running the site

### First-time setup

#### The Setup Wizard (`/setup/`)

The Setup Wizard asks for the boundary of the area the site covers and shows that
boundary on a map for you to confirm. The boundary can be:

- a zipped shapefile. A *shapefile* is a map saved as several <!-- defines: shapefile -->
  files that share one name and differ only in their endings, such as `.shp` and
  `.dbf`. Zip all of the files together for the upload.
- a KML file. *KML* is the map format Google Earth saves. <!-- defines: kml -->
- a GeoJSON file. GeoJSON is a plain-text format for map shapes <!-- defines: geojson -->
  and the facts attached to them, such as a name and an area.
- the area's bounding coordinates in decimal degrees, typed in.

You can also start without a boundary. With a boundary, the wizard downloads public
records for the area: basins, parcels, streams and monitoring stations. You choose every
parcel that overlaps the boundary or only those on the organization's list. The basin
and parcel downloads cover California only.

- **Where it is.** Click **Settings** in the top bar, beside your sign-in name, then
  **Setup Wizard**. An administrator sees the Settings button. On a site with `ACCESS_CONTROL_ENFORCED=False`, every signed-in person sees it.
- **Who can open it.** Only a signed-in administrator can open it. On a site with
  `ACCESS_CONTROL_ENFORCED=False`, any signed-in person can open it. Create the
  superuser (section 7) first.
- **Its last step.** **Enable all** turns on every switched-off station inside the
  boundary. The populate step creates stations switched off, and the schedule fetches
  data only for stations that are on. Over SSH, `activate_stations` does the same:
  `docker compose exec web python manage.py activate_stations --boundary-name "<the boundary's name>"`.

<!-- defines: api_key -->
#### External data API keys

An *API key* is a long password that lets OpenH2O fetch data from another
organization's service without a person signing in. Keep each key secret.

CDEC (the California Data Exchange Center), USGS and the California Department of Water
Resources' Water Data Library and SGMA Portal do not need a key. Three sources need a key.
Set each key in `.env`, then run `docker compose up -d`:

| Source | `.env` setting | Get a key from |
|--------|----------------|----------------|
| CIMIS (the California Irrigation Management Information System) | `CIMIS_API_KEY` | https://cimis.water.ca.gov (register, then App Key) |
| NOAA's Climate Data Online | `NOAA_CDO_TOKEN` | https://www.ncdc.noaa.gov/cdo-web/token |
| OpenET (satellite evapotranspiration) | `OPENET_API_KEY` | https://etdata.org (account, then API key) |

Until its key is set, CIMIS or NOAA shows as needing a key on the monitoring page,
and a sync skips it. OpenET is not a station source. `sync_all` never syncs it, and
its figures arrive through `sync_openet_parcels` (OpenET and rain, below).

USGS also offers an optional key, free from https://api.waterdata.usgs.gov/signup/. USGS
accepts more requests an hour from a site that sends a key, and asks any site making
more than a few requests an hour to use one. Set it as `USGS_API_KEY` in `.env`; OpenH2O
then sends it with every request to the USGS Water Data APIs.

#### Map backgrounds

The maps draw their background from outside services on every page load: three backgrounds behind two buttons, Map and Aerial.

| Background | Button | Streams from | Needs a key? |
| --- | --- | --- | --- |
| Aerial (the default): Esri World Imagery and labels | Aerial | `server.arcgisonline.com` | No |
| Dark map: OpenFreeMap vector tiles, fonts and symbols | Map, in the dark theme | `tiles.openfreemap.org` | No |
| Light map: the same OpenFreeMap tiles, drawn light | Map, in the light theme | `tiles.openfreemap.org` | No |

There is nothing to set up or back up for the background. The background fails to load when Esri or OpenFreeMap cannot be reached, and OpenH2O's own layers (use areas, wells, diversions and boundaries) still draw on top. The map program and the page scripting library load from `unpkg.com`, so on a network with no internet access, no map appears at all.

<!-- defines: smtp -->
#### Email and password reset (SMTP)

*SMTP* is the standard way a program hands outgoing email to a mail provider. With
an SMTP account, the site can send email. The most important email it sends is the
password-reset link.

A signed-in person can change their own password without any email setup. They
click their email address at the top of the page to open their profile page, then
click **Change password**. The **Forgot password?** link on the sign-in page emails a reset link,
so it needs a mail provider. Until the site has SMTP settings, the reset page says
the site does not send email. If someone forgets their password, an administrator can set
a temporary password for them on the Users page.

Set these in `.env`, then run `docker compose up -d`:

```bash
EMAIL_HOST=smtp.your-provider.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=<smtp-username>
EMAIL_HOST_PASSWORD=<smtp-password-or-app-password>
DEFAULT_FROM_EMAIL=noreply@your-domain.com
```

Any SMTP provider works. Two common choices:

- **Gmail:** host `smtp.gmail.com`, port `587`, the full Gmail address as the user,
  and a 16-character App Password as the password (Google Account, Security, 2-Step
  Verification, App passwords). Gmail limits how much it sends in a day.
- **A transactional email provider, a service built to send a website's email, such
  as Resend, Postmark or Amazon SES:** these services send from an address at your
  own domain.

Send a test email:

```bash
docker compose exec web python manage.py sendtestemail you@example.com
```

#### Signup email verification

`ACCOUNT_EMAIL_VERIFICATION` decides whether a person who signs up must confirm
their email address before they can sign in. It takes `none`, `optional` or
`mandatory`.

Leave it unset. When it is unset, the site chooses a value from `EMAIL_HOST`. With a
mail server, a person who signs up must confirm (`mandatory`). Without one, they sign
in at once (`none`), so a site with no mail server never holds an account that is
waiting for an email it cannot send.
Accounts an administrator adds on the Users page and the account `ensure_superuser`
creates are confirmed when they are made. If the setting is `mandatory` on a site
with no mail server, each person who signs up waits for an email the site cannot
send. A value other than the three stops the container at start with an
error that names the value.

This matters only where sign-up is open. `ACCESS_CONTROL_ENFORCED` is `True` by
default. With that value, sign-up is closed and an administrator adds each account.

<!-- defines: cron -->
### Scheduled jobs

OpenH2O uses cron to fetch new readings, run its calculations and check its own
health. The jobs are in `crontab.txt`:

| Job | Schedule | Purpose |
|-----|----------|---------|
| `run-sync.sh cdec usgs` | Every hour | Stream and reservoir readings, and USGS well readings |
| `backup.sh` | Every day at 1:25 | Backs up the database and the uploaded files into the `backups` folder (Database backup, below) |
| `run-sync.sh dwr_wdl dwr_sgma noaa cimis` | Every day at 2:00 | Groundwater levels, and NOAA climate data and CIMIS weather once their keys are set |
| `run_accounting --open-periods --trigger schedule` | Every day at 3:30 | Calculates every reporting period that is not finalized, after the 2:00 sync (The nightly calculation, below) |
| `run_health_checks` | Every 6 hours | Checks the database, the disk, the certificate, the migrations and the data sources |
| `sync_openet_parcels` | The 8th of each month at 4:15 | Asks OpenET for the monthly crop ET and rain of every OpenET field that overlaps a use area (OpenET and rain, below) |
| `prune_old_data --confirm` | The 1st of each month at 3:00 | Deletes old records (Data pruning, below) |

The times are in the server's own time zone. A station's page shows when OpenH2O next
reads that station's data. The page gives that time in the site's time zone. Set the
site's time zone with `set_organization --time-zone`. A site whose organization's name
was never set uses the `TIME_ZONE` setting in `.env`. Set the server's clock to the same
zone. Until its key is set, the schedule skips CIMIS or NOAA with one line in the log.

`check_conformance` is not on the schedule, because its answer changes only when
someone loads data or turns on a new source. Run it after the organization's own
records are loaded (section 9), and before the data is shared or published. It exits
with an error code when it finds a gap, so a script can stop on it.

```bash
docker compose exec web python manage.py check_conformance
```

#### Carry-over: `rollover_allocations`

`rollover_allocations` takes what is left of each groundwater allocation in a closed
water year and writes it as an opening amount for the next water year. The site shows
that amount as Carried forward. The seven jobs in `crontab.txt` do not include this
command, and `make install-cron` installs only that file's jobs. No setting, page or
button starts it. Run it by hand once a year, inside the `web` container:

```bash
docker compose exec web python manage.py rollover_allocations --water-year 2025
```

The scheduled jobs use `exec -T`. This command, run by hand in a terminal, does not need
it.

The closed water year is the one you name with `--water-year`, by the calendar year it
ends in. `--water-year 2025` is "WY 2024-2025" with the site's water year start month at
10 (October, the default). It is "2025" with a January start. The command writes entries
for the year after it. It does not check that the year has ended. The command still runs
if any reporting period in the year is not yet finalized, but it first says the
carry-over is provisional. A later run replaces it with the readings, crop ET and
corrections current at that time.

Run the command after the year ends. It is best to wait until every reporting period in
the year is finalized and OpenET has sent every month of it. A month's OpenET figures
usually appear in the first week of the next month. Wait until after the first week of
the month after the year ends. The scheduled `sync_openet_parcels` job fetches the
figures at 04:15 on the 8th of each month, by the server's clock.

Run the years in order. The amount carried into a year comes from the entry that the
previous year's run wrote into it. A year with no such entry counts 0 carried in. Debts
and surpluses build from one year to the next only if every year has been rolled over.

Check the year-end choice before you run it:

- Set each zone's choice on its zone page: "Carry it forward as a credit" or "Let it
  expire (use-it-or-lose-it)". "Use the site default" clears it.
- A zone with a blank choice uses the site default. Set the default on Delivery
  Settings, under "Unused allocation at year-end". It starts as carry forward.
- A changed choice leaves entries already written alone. It applies from the next run.

The command takes these options:

- `--water-year`: required whole number. The closed water year, as described above.
- `--anchor-month`: whole number. Picks which reporting periods make up the water year,
  for this run only. The site's start month is used if you leave it out. Labels keep the
  site's setting.
- `--dry-run`: a dry run writes nothing. It prints the figures and the closing line. <!-- defines: dry_run -->
- `--anyway`: writes the carry-over while a month is waiting for OpenET (see "If the
  command stops").

##### What it writes

The command reads and writes only groundwater (water type `GW`). Surface water does not
carry over in OpenH2O, whatever a zone's year-end choice says. Amounts are in signed
acre-feet to 4 decimal places. A positive remainder is a surplus. A negative remainder
is a debt. A debt is always written and is carried forward one for one until it is
repaid; no setting stops it. A zero remainder is written as 0.0000.

A zone gets an entry if it had a groundwater allocation plan in the closed year. Its
remainder is the year's allocation plus the amount carried in, less billable groundwater
use. The entry has origin `allocation_carryover` and records the source year and the
amount. If the zone's year-end choice is to expire, a surplus is dropped and the zone
does not get an entry.

A water account gets an entry if it had a share of a groundwater allocation in the year.
Its remainder is that share plus the account's credit rows for the closed year, less the
groundwater charged. The entry is a credit row with origin `carried_forward` and water
type groundwater, described as carried forward from the closed year. An account's
surplus expires, and the account does not get an entry, only when every zone the account
has a groundwater plan in is set to expire.

The output has a line for each zone with a groundwater allocation plan in the year, and
for each account with a share of one. Each line shows the allocation, the amount carried
in or the credits, the amount used, the remainder, and what happens to the remainder. A
closing line counts the zone entries, the account entries and the expiring surpluses.

##### If the command stops

A month is waiting for OpenET when it has ended and a use area inside an OpenET field
has no crop ET figure for it. The current month never counts. The check runs only while
the `datasync` module is on, and only on periods not yet finalized. A finalized year
rolls over without it.

The command does the following if a month is waiting and you gave neither `--anyway` nor
`--dry-run`:

- writes nothing
- lists each waiting month with up to 5 use area numbers, then "and N more"
- exits with status 1

A dry run never stops for a waiting month. It prints the waiting months above the
figures.

The month's crop ET figures for those use areas must arrive from OpenET to clear the
wait. They arrive through the scheduled `sync_openet_parcels` job, or you can run
`sync_openet_parcels` by hand. Then run `rollover_allocations` again.

Add `--anyway` to write the carry-over without waiting. Extraction from a well without a
meter is estimated from the month's crop ET. A waiting month has no crop ET, so it has
no estimate, and that extraction is left out. Meter readings still count. The output
lists the waiting months. Run the command again once the figures arrive; that run
replaces the carry-over.

The command also stops in these cases:

- No reporting period falls in the water year, or the year has no allocation plan at
  all: an error and exit status 1.
- The next water year is finalized: a database error, because that year's rows are
  locked.

##### Running it again

A second run for the same year is safe. It replaces only the entries this command wrote
into the next year: zone entries of origin `allocation_carryover`, and account entries
of origin `carried_forward` from that closed year. The year's other credit rows stay,
such as managed recharge and canal seepage pool rows. A second run on unchanged records
gives the same totals, and no amount is banked twice.

Zones are written in one transaction and accounts in a second. The new zone entries sit
beside an earlier run's account entries if a run fails between the two. Running the
command again repairs this.

##### Where the result shows

- Zone page: the Available by source list and the Carried forward column of the budget
  table.
- Account page: the Credits cell and the "Credits by source and date" list. The Accounts
  table's Remaining column includes the carried-forward amount.
- Help pages:
  - Help > Glossary, "Carry-over"
  - Help > Allocations & ceilings, rows "Carry-over" and "Carry-over with a month
    waiting for OpenET"
  - Settings explained, row "The year-end choice"

#### The nightly calculation

The nightly `run_accounting --open-periods` skips finalized periods, so it leaves a
finalized month's figures as they are, but those figures can still change. An
administrator's correction or void of a record inside a finalized water year
recalculates the months that record covers, for most kinds of record, and the
administrator's reason is recorded. `run_calculations --force` recalculates one month at
a time and overwrites the month's figures that differ. It prints a warning, and the
change history records "--force on a finalized period". `run_calculations` without
`--force` refuses a month inside a finalized water year. An
administrator can also reopen a finalized year, with a reason, after which the nightly
calculation may change it.

You can also run the calculation by hand, for one water year or one month:
`docker compose exec web python manage.py run_accounting --period "WY 2025-2026"` or
`--month 2026-03`. Only one calculation runs at a time. A second command queues its
request and exits, and the running calculation takes up that request once it finishes.

#### Installing the schedule

`scripts/run-sync.sh` first runs `docker compose up -d`, which restarts the containers
if a server restart left them stopped. It then runs each sync and writes to `sync.log`
in `$OPENH2O_LOG_DIR`. When a sync command exits with an error and `OPENH2O_NTFY_URL` is
set, the script sends an alert through ntfy, a service that delivers notifications to a
phone or a browser. When every station of a source fails, the command exits with an
error only on the third run in a row. A source without its key, or switched off, ends
without an error, so no alert goes out.

Install the schedule with one command, `make install-cron`, and leave `crontab.txt` as
shipped. The command writes this checkout's folder into the schedule as `OPENH2O_DIR`,
and a log folder as `OPENH2O_LOG_DIR`, by default `openh2o-logs` in the home folder of
the account that runs the command. It creates that folder. To put the logs somewhere
else, add `OPENH2O_LOG_DIR=` and the folder to the command, as in
`make install-cron OPENH2O_LOG_DIR=/var/log/openh2o`. If the account cannot write to
that folder's parent, create the folder first and give the account ownership of it. For
failure alerts, put `OPENH2O_NTFY_URL=` in `.env`, followed by the address of an ntfy
topic, the channel your alerts go to. The command copies the address into the schedule,
because the scheduled script does not read `.env`. Then install the schedule:

```bash
make install-cron
# check:
make show-cron
```

`make install-cron` writes the jobs as one block between a line that begins
`# BEGIN OpenH2O schedule` and a line that begins `# END OpenH2O schedule`, and keeps
every other line of the installed schedule. Running the command again replaces the
block, so the jobs never run twice; run it again after changing `crontab.txt` or the log
folder. Do not edit inside the block, because the next run replaces it. When the
installed schedule holds OpenH2O jobs without the BEGIN and END lines, the command stops
and leaves the schedule as it was. Open that schedule with `crontab -e`, delete the
OpenH2O lines (`OPENH2O_DIR`, `OPENH2O_LOG_DIR` and every job), and run
`make install-cron` again. If `crontab -l` does not show a `backup.sh` line, run
`make install-cron` again.

### OpenET and rain

Google Earth Engine is Google's service for <!-- defines: google_earth_engine -->
analyzing satellite imagery.

The OpenET job runs each month on every value of `OPENET_MODE` in section 12: `fields`,
`api` and `gee`. The job does not pass dates, so it asks for every month from the first day of the
earliest water year not finalized to the end of last month. On `fields` and `api`, the
job skips with one line in its log and does not send a request until `OPENET_API_KEY` is
set. The OpenET job writes its errors to `openet.log` and does not send an alert.

The OpenET job does not run `sync_precip_parcels`, and `sync_precip_parcels` is not on
the schedule. Run `sync_precip_parcels` by hand for each new period on `api` and `gee`,
with `--start-date` and `--end-date` (Phase 4 of the AI operator guide). On those two
settings OpenET does not send rain. A use area not matched to OpenET's fields gets a
month's rainfall only from `sync_precip_parcels`. `sync_precip_parcels` reads gridMET
rainfall through Earth Engine. It stops with an error when Earth Engine is not set up in
`GEE_PROJECT`, `GEE_SERVICE_ACCOUNT_EMAIL` and `GEE_SERVICE_ACCOUNT_KEY_FILE`.
`docs/earth-engine-tier-setup.md` explains that setup.

OpenH2O still calculates a month without rain on record. That month's effective
precipitation is 0. Its ETAW equals its crop ET. On a use area with a well and no meter
reading, the month's calculation page says that rain was not counted. The water year's
page lists these months for every use area. It also lists months with rain for only some
fields.

`sync_openet_parcels --whole-area` fills the Map page's crop ET layer, which shades every OpenET
field inside or crossing the site's boundary. The monthly job in `crontab.txt` runs
`sync_openet_parcels` without this option, so you run it by hand. First, in `.env`, set
`OPENET_FIELDS_PER_REQUEST` to the "Max Field IDS" figure in your account's status, and set
`OPENET_MONTHLY_BUDGET` to the account's allowance. Both default <!-- defines: openet_budget -->
to 100, the free account's figures. The site reads the area a lookup may cover from that status,
and reading it does not cost a request.

A run sends lookups, which give OpenET an area and return the numbers of its fields. It also
sends requests for a batch of fields' outlines or monthly crop ET and rain.
A dry run shows what a command would send and does not send a lookup, <!-- defines: dry_run -->
outline or figures request. `--dry-run` with `--whole-area` lists your site's requests and a total,
which ends "or more" until the lookups are answered.

The site counts a request when it sends it and takes it off the count if OpenET refuses it or
cannot be reached. Its month starts at 00:00 UTC on the 1st, as OpenET's does. When the count
reaches `OPENET_MONTHLY_BUDGET`, the run stops.
Any later run of `sync_openet_parcels`, the monthly job on the 8th included, continues the
use areas' own lookups, their fields' outlines and those fields' monthly figures. It skips
lookups already answered and outlines already stored. Only another `--whole-area` run
continues the rest, as the stopped run's message says: the boundary's lookups not yet
answered, the outlines of fields that only those lookups listed, and those fields' missing
months of figures.

### Handing a site over

A consultant who sets up a site for an organization starts with their own host
administrator account. Before handing the site over:

1. Add the organization's administrator with **+ Add user** on the Users page. Then
   choose **Host administrator** as their role. If two people at the organization
   will share the job, add both.
2. In `.env`, change the two lines from section 7 to the new host administrator's email
   address and a new password. OpenH2O uses these lines only when the site has no host
   administrator, such as after the database is wiped. It then creates the host
   administrator from them, so a wiped site comes back with the organization's account.
3. The organization's host administrator signs in and chooses a new password. Then
   they click **Deactivate** beside the consultant's account.

The change history keeps the consultant's work under the consultant's name. The database
refuses to change or delete a recorded change, and refuses to delete the record of who
made it. Someone who can write to the database directly can still change that record
(Data pruning, below). Anyone who can sign in to the server can still change any
account's password or email address with the commands in section 7. The organization
should know who holds the server's logins after the handover.

### Upgrades

To upgrade a site that holds the organization's records, run one command in the
checkout:

```bash
cd /path/to/openh2o
make upgrade
```

`make upgrade` updates the code and the database tables and leaves the records as they
are. It runs these steps in order and stops at the first one that fails:

1. It fetches the new version and compares it with the files edited on this server. If
   the new version changes a file edited here, `make upgrade` stops before changing
   anything and names the file.
2. It backs up the database and the uploaded files, as the nightly backup does
   (Database backup, below). If the backup fails, it stops and changes nothing.
3. It moves the code to the new version. If this checkout has commits of its own, it
   stops here.
4. It rebuilds and restarts the containers. The website applies the database updates as
   it starts.
5. It waits for the website to answer, runs the health checks, and prints the old
   version, the new version and the name of the backup.
6. If the upgrade succeeded and `make install-cron` wrote the installed schedule, it
   refreshes the schedule, keeping its log folder, so a job the new version added to
   `crontab.txt` starts running. If the schedule came from anywhere else, it prints one
   sentence saying to run `make install-cron` (Scheduled jobs, above).

The footer of every page then shows the version the site runs. `make upgrade` runs on a
site that carries `.production-lock` (below).

The same command now also brings PostgreSQL and PostGIS, the database programs, up to
date. It rebuilds the database container with the newest PostgreSQL 16 release and the
newest PostGIS 3 made for it.

Run `git describe --tags --always` and note the version it prints before the first
upgrade from a version of OpenH2O made before this change. That upgrade runs the earlier
version's script. That script does not print the old version and names only one of the
two backup files if the rebuild fails. Copy both backup files somewhere else after the
upgrade, because the site keeps only its newest 14 backups. The files are in the
`backups` folder and have the same date and time in their names:
`openh2o-<date>-<time>.dump` and `media-<date>-<time>.tar.gz`.

That upgrade also does a one-time step as the website starts. It removes two PostGIS
add-ons that OpenH2O does not use, updates PostGIS inside the database and rebuilds the
database's indexes. The records do not change. The website does not answer until the
step is finished. The whole upgrade kept the site unreachable for about 22 seconds on a
site with about 300,000 rows. A larger database takes longer.

Read `docker compose logs web` if `make upgrade` reports a failure. It shows a line
beginning `prepare_database:` as each part of the step finishes. It shows an error
naming the part that failed if the step fails. Correct the cause, then run
`docker compose up -d` and `docker compose restart caddy`, or go back, if the log shows
an error. Run `make upgrade` again if the build itself failed. A large site may still be
doing the step if the build finished and the log does not show an error. Wait until
`docker compose ps` shows `web` as healthy, then run `docker compose up -d` and
`docker compose restart caddy`.

**Going back** takes more than the old code, because parts of the updated database do
not work with the earlier PostGIS. It also restores the backup that `make upgrade` made
before it changed anything. Run these commands with the version you noted and those two
backup files, not later ones. Copy the two files back into `backups` first if they are
no longer there. They work after an upgrade that finished and after one that stopped
because the step failed.

```bash
git reset --keep <old version> &&
APP_VERSION=<old version> docker compose up -d --build &&
scripts/restore.sh backups/<dump file> backups/<media file> --yes &&
docker compose restart caddy
```

Going back loses every change made on the site since that backup. `git reset --keep`
stops if a file edited on this server differs between the two versions, and then the
other commands do not run. Save a copy of your edits, run `git checkout -- <file>` and
run the commands again if that happens. Then make your edits again, and run
`docker compose up -d` and `docker compose restart caddy`. The next `make upgrade` moves
the site to the new version again.

When `make upgrade` stops at the first step and names a file, that file has local edits on
this server. Save a copy of your edits, run `git checkout -- <file>` with that file's name
and run `make upgrade` again. Then make your edits again in the updated file. Do not copy
the saved file over the new one, because that would undo the update's own changes.

When the website does not answer after the rebuild, `make upgrade` prints the website's
last 50 log lines, the version the site ran before and the names of the backup files it
took before it changed anything. Read those lines for the error, correct it, and run
`docker compose up -d`.

Never use `make deploy` to upgrade. It is the target for the project's own
demonstration site, and it replaces that site's database with demonstration data.
It refuses to run in a checkout without a file named `.demo-host`. Never create that
file on a site that holds records.

#### Protecting a live installation (`.production-lock`)

`make up`, `make down`, `make build` and `make fresh` stop, rebuild or reset the
containers, and `make fresh` deletes the database. Once the site holds the
organization's records, protect the site from these commands. Create an empty file named
`.production-lock` in the checkout:

```bash
touch .production-lock
```

With the file in place, those four commands refuse to run and say why. Git ignores
the file, so a new clone comes without one. Create it on each site as soon as real
records arrive. To run one of the four commands anyway, remove the file, run the
command and create the file again:

```bash
rm .production-lock
make down
touch .production-lock
```

`make upgrade` still runs with the file in place, because upgrading the site is its
purpose. The file also stops the demonstration commands (`make demo`,
`make remove-demo`, `make reset-demo`, `make snapshot-demo` and `make calc-rebuild`) and
the scripts behind them (`scripts/reset-demo.sh` and `scripts/snapshot-demo.sh`), except
in a checkout that also holds `.demo-host`, as the public demonstration site's does. The
file cannot stop `docker compose down -v`, which deletes the database, so never run that
command on a site that holds records.

### Health checks

Run them at any time:

```bash
docker compose exec web python manage.py run_health_checks
# or: make health
```

For output a monitoring tool can read:

```bash
docker compose exec web python manage.py run_health_checks --json
```

### Data sync

Sync every data source that is turned on, or one source:

```bash
docker compose exec web python manage.py sync_all
docker compose exec web python manage.py sync_source cdec
# or: make sync
```

A sync fetches from the live public services. A source whose key is missing is skipped
until the key is in `.env`. The Update readings now button on a station's page updates
that station in the background, over the same period as the scheduled sync. Only an
Operator or Administrator sees the button. The command `sync_source` updates one
station the same way. It takes the data source's short name and `--station` with the
number in the station page's address. The command `sync_source usgs --station 12`
updates the USGS station whose page is `/datasync/stations/12/`. Stations of the
Entered by hand source are never synced; a person types their readings on each station's
page.

A source can change a reading after publishing it. When a sync fetches a different value
for a reading OpenH2O holds, the new value becomes the reading. The earlier value stays
on the station's list of revised readings until pruning removes it, struck on the
station's page while the reading is among its ten newest. Calculations do not read
station readings, so no water figure changes. A USGS sync with no start or end date asks
USGS only for its changes of the last 7 days. After a site has been off longer, run one sync with a
start date to catch up:

```bash
docker compose exec web python manage.py sync_source usgs --start 2025-01-01
```

That sync covers readings dated on or after the start date at stations with syncing on,
and adds any of them OpenH2O does not hold.

### Data pruning

`prune_old_data` deletes:

- sync logs and health-check results older than a year
- published readings OpenH2O received more than a year ago, whatever date they describe,
  unless OpenH2O received a newer value for the same reading within the year
- every record more than a day old that OpenH2O keeps while work waits for a person or
  runs in the background: an import upload nobody finished, a finalize run, and a Setup
  Wizard step, finished or not
- a revised reading with its earlier values, once OpenH2O received the newest of them
  more than a year ago

It keeps readings at Entered by hand stations.

See what would be deleted, without deleting anything:

```bash
docker compose exec web python manage.py prune_old_data
# or: make prune
```

To delete those records:

```bash
docker compose exec web python manage.py prune_old_data --confirm
```

Pruning leaves the change history alone: the database refuses any command that would
change or delete a recorded change. Three things still remove changes. Loading the
demonstration data deletes the changes the load made, except those that finalized its
water year WY 2024-2025. Removing the demonstration data deletes the changes the load
and the removal made, and no others.
`clear_change_history --golden-build`, used only to build the demonstration, empties the
whole change history.

OpenH2O keeps the record of who made each change, the signed-in person or the command,
apart from the change itself. The database refuses to delete an entry of that record but
allows changing one, because OpenH2O adds a reason to an entry as it records a change.
Anyone who can write to the database directly can still change an entry.

### Running tests

```bash
make test
```

`make test` checks that the image matches the code, then runs the test suite with
every module of OpenH2O switched on, under the development settings the tests are
written for. `make test T=tests/test_example.py` runs one file. CONTRIBUTING.md says how a
programmer runs a test against edited code without rebuilding the image.

### Backups and restore

#### Database backup

The schedule backs up the site every night at 1:25 with `scripts/backup.sh`, and
`make upgrade` runs the same script before it changes anything. To back up by hand, run
it in the checkout:

```bash
scripts/backup.sh
```

It prints one line saying what it wrote, or why it failed. It writes into the `backups`
folder in the checkout. The date and time in each name are when the backup started:

- `openh2o-<date>-<time>.dump` holds every record in the database, in PostgreSQL's own
  backup format.
- `media-<date>-<time>.tar.gz` holds the uploaded files, such as feedback screenshots
  and the site's logo.
- `last-backup.json` records the newest backup that worked: the two file names, their
  sizes and the number of tables in the dump.

Before it keeps a dump, the script reads it back and counts the tables in it.
When the dump cannot be read, or holds fewer tables than the database, the script
deletes it, writes the reason to `last-backup-failure.json` and stops with an error.
When `OPENH2O_NTFY_URL` is set in the schedule, it also sends an alert. After each
backup that works, it deletes all but the newest 14 of each kind of file. To keep a
different number, add a line such as `OPENH2O_BACKUP_KEEP=30` to the schedule with
`crontab -e`, above the line that begins `# BEGIN OpenH2O schedule`. `make install-cron`
keeps it. The
schedule writes the script's log to `backup.log` in `$OPENH2O_LOG_DIR`. A run by hand
writes it to `backups/logs`.

The `backups` folder is on the same disk as the database, so a failed disk takes both.
Copy the folder to another disk or another computer on a schedule, or mount another
disk at `backups`. Keep a copy of `.env` too, apart from the backups. It holds
`SECRET_KEY` and the database password, so store it as carefully as a password. Caddy's
certificates are not backed up, because Caddy obtains them again.

#### Database restore

`scripts/restore.sh` replaces every record on the site with a backup's. Give it the
dump and, to restore the uploaded files as well, the media file with the same date and
time:

```bash
scripts/restore.sh backups/openh2o-20261019-012500.dump backups/media-20261019-012500.tar.gz --yes
```

Without `--yes`, it says what it would replace and stops. Without the media file, the
uploaded files stay as they are. The script first backs up the site as it is and prints
that backup's name, so restoring that file undoes a restore of the wrong one. That
safety backup leaves older backups in place, including the file being restored. Then it
stops the website, empties the database, loads the backup and starts the website again.
The scheduled syncs and backups skip their turn while it runs. As the website starts, it
brings a backup taken on an older version up to the version the site runs. At the end,
the script prints the number of rows in each table and runs the health checks.

On this version, `scripts/restore.sh` restores backups made before the database change
and backups made after it. Older backups name a PostGIS add-on that the current database
does not have, so the script leaves those entries out, prints how many it left out, and
restores every record. A site that went back to an earlier version cannot load a backup
made after the upgrade.

### View logs

```bash
docker compose logs web          # the website
docker compose logs db           # the database
docker compose logs caddy        # Caddy
docker compose logs -f web       # follow the website's log as it is written
```

Those logs show whether something is broken. Caddy also keeps a record of each
visit, which shows when each page was opened:

```bash
docker compose logs caddy | grep 'handled request'       # recent visits
docker compose exec caddy cat /var/log/caddy/access.log  # the copy that is kept
```

The first command reads what the Caddy container has written since it last started.
A rebuild (`docker compose up -d --build`) replaces the container and its log. The
second command reads a file kept on its own Docker volume, and that file survives a
rebuild.
Use the first to watch visits as they arrive, and keep the second as the record.

Each line records one request: the time, the address it came from, the page or file
asked for, and a three-digit status code. The common codes are `200` for served,
`302` for sent to another page, `404` for not found and `500` for an error in
OpenH2O. One person
opening one page writes several lines, because the styling, the fonts and the map
tiles are each a request of their own. The kept file has one machine-readable record
per line, with its time as a count of seconds since 1 January 1970. To list the pages and files asked
for:

```bash
docker compose exec caddy grep -o '"uri":"[^"]*"' /var/log/caddy/access.log | tail -50
```

When the kept file reaches 10 MB, Caddy sets it aside and starts a new one, and
Caddy keeps five of the older files. The record therefore stays at 60 MB or less
without anything to install or schedule. On a busy site, that much log covers a
shorter span of time. Check how much yours holds:

```bash
docker compose exec caddy ls -lh /var/log/caddy/
```

To keep visits for longer, copy the file elsewhere on a schedule. Leave the size
limit as it is, because the limit stops the log from filling the disk.

The website checks its own health every 15 seconds from inside its container, so those
checks never pass through Caddy and stay out of the visit record. They do appear in
`docker compose logs web`.

---

<!-- defines: environment_variable --><!-- defines: wsgi_gunicorn --><!-- defines: oauth -->
## 12. Environment variables reference

An *environment variable* is a named value a program receives when it starts. Each
line of `.env` sets one environment variable, and every name in the tables below is
an environment variable.

Two terms in the tables need explaining:

- **Gunicorn** is the web server inside the website container. It receives each
  request and hands it to OpenH2O's code. WSGI is the standard way a Python web
  server makes that handover, which is why one of OpenH2O's files is named
  `wsgi.py`.
- **OAuth** lets staff sign in with an existing Google account in place of a
  separate OpenH2O password. Google confirms who they are. The *client ID* and
  *client secret* are the two values Google issues so that it recognizes this site.

### The site and its security

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `SECRET_KEY` | Yes | none | The key the site signs its cookies with. The site refuses to start without it |
| `DJANGO_SETTINGS_MODULE` | Yes | `config.settings.production` in the compose file and `manage.py`. `config.settings.local` in `config/wsgi.py` and `config/asgi.py` | Use `config.settings.production` on every site. Outside Docker, the web server needs it in its environment, as [docs/INSTALL-WITHOUT-DOCKER.md](docs/INSTALL-WITHOUT-DOCKER.md) shows |
| `ALLOWED_HOSTS` | Yes, under production | empty | The addresses the site answers at, separated by commas. The production settings refuse to start when it is empty, and they always add `127.0.0.1` and `localhost` |
| `CSRF_TRUSTED_ORIGINS` | For a site at a domain | empty | The `https://` addresses from which the site accepts a submitted form, separated by commas. Leave it empty on a site without HTTPS |
| `SECURE_SSL_REDIRECT` | No | `True` | Redirects plain `http://` requests to `https://`. Set `False` on Branch A |
| `SESSION_COOKIE_SECURE` | No | `True` | Sends the sign-in cookie only over HTTPS. Set `False` on Branch A |
| `CSRF_COOKIE_SECURE` | No | `True` | Sends the form-check cookie only over HTTPS. Set `False` on Branch A |
| `ACCESS_CONTROL_ENFORCED` | No | `True` | Closes sign-up and keeps the administrator pages for administrators. Set `False` only on an open demonstration site, where anyone may sign up. A viewer stays read-only either way |
| `OPENH2O_SITE_ADDRESS` | No | `:80` | The address Caddy answers at. With a bare domain such as `water.example.org`, Caddy obtains a certificate (section 4, Branch B). Caddy reads the setting when its container starts, so run `docker compose up -d` after a change |
| `OPENH2O_FORWARDED_PROTO` | No | `https` | Caddy passes each request to OpenH2O as HTTPS unless this setting is `http`. Set it to `http` for Branch A in section 4. Leave it unset for Branches B and C. Caddy reads the setting when its container starts. Run `docker compose up -d` after changing it |
| `OPENH2O_MODULES` | No | every module except `reporting` | The modules of OpenH2O the site runs, separated by commas, or `all`. The list must include `core`, `geography`, `measurements` and `standards`. A list that leaves out a module another module needs stops the site at start with an error that names the missing module. The demonstration needs every module in the default |
| `SOURCE_CODE_URL` | No | `https://github.com/Open-H2O/openh2o` | The address the Source code link at the foot of every page points at. An organization that runs a changed copy of OpenH2O for its users sets this to where it publishes its changes (section 13 of the AGPL). The site ignores a value that does not start with `http://` or `https://`, logs a warning at start and keeps the default link |
| `TIME_ZONE` | No | `America/Los_Angeles` | The site's time zone |
| `LOG_DIR` | No | `/app/logs` | The folder for the error log, `openh2o.log`. The log rotates at 10 MB and keeps five older files beside the live one. Inside Docker it is on the `logs_data` volume |
| `SENTRY_DSN` | No | empty | The address of a Sentry or GlitchTip server that receives a report when a page fails with a server error. Blank sends nothing. A report holds the error's type and the lines of code it passed through, not its message or anything a person typed. `python manage.py error_report_test_event` sends a test report |
| `SENTRY_ENVIRONMENT` | No | `production` | The name the reports carry, such as `staging` for a test copy of the site |
| `DJANGO_SUPERUSER_EMAIL`, `DJANGO_SUPERUSER_PASSWORD` | No | empty | Create the first host administrator when the site has none (section 7) |
| `DJANGO_SUPERUSER_USERNAME` | No | the email address | The username for that account |
| `GUNICORN_WORKERS`, `GUNICORN_THREADS`, `GUNICORN_TIMEOUT` | No | `3`, `4`, `60` | How many requests the web server handles at once, and how many seconds it gives each one |

### The database

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `POSTGRES_DB` | No | `openh2o` | The database's name |
| `POSTGRES_USER` | No | `openh2o` | The database user |
| `POSTGRES_PASSWORD` | Yes, under production | `openh2o` | The database password. The production settings refuse to start when it is empty or is one of `openh2o`, `postgres`, `password` or `changeme`. They check those values only and do not measure strength. Set it before the first start (section 3), and avoid `@`, `:`, `/` and `#` |
| `DATABASE_URL` | No | built by the compose file | The database's address. The compose file builds it from the three settings above and ignores a value in `.env`. Outside Docker, set it in `.env` |

### Email

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `EMAIL_HOST` | No | empty | The SMTP server |
| `EMAIL_PORT` | No | `587` | The SMTP port |
| `EMAIL_USE_TLS` | No | `True` | Encrypt the connection to the SMTP server |
| `EMAIL_HOST_USER` | No | empty | The SMTP user |
| `EMAIL_HOST_PASSWORD` | No | empty | The SMTP password |
| `DEFAULT_FROM_EMAIL` | No | `noreply@localhost` | The sender address. Set it to an address at your own domain |
| `EMAIL_BACKEND` | No | SMTP under production; printing to the log under the development settings | How the site sends email |
| `ACCOUNT_EMAIL_VERIFICATION` | No | follows `EMAIL_HOST`: `mandatory` with a mail server, `none` without | Whether a person who signs up must confirm their email address: `none` lets them in at once, `optional` sends the email without waiting, `mandatory` waits for the confirmation. Any other value stops the site at start |

### Data sources

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `CIMIS_API_KEY` | For CIMIS | empty | CIMIS's key (section 11) |
| `NOAA_CDO_TOKEN` | For NOAA | empty | NOAA's key (section 11) |
| `OPENET_API_KEY` | For OpenET | empty | OpenET's key (section 11) |
| `USGS_API_KEY` | No | empty | USGS's free key. USGS accepts more requests an hour from a site that sends it (section 11) |
| `OPENET_MONTHLY_BUDGET` <!-- defines: openet_budget --> | No | `100` | OpenH2O stops sending OpenET requests when the month's count reaches this number. Raise it to the account's allowance |
| `OPENET_FIELDS_PER_REQUEST` | No | `100` | The "Max Field IDS" figure in OpenET's account status. Each request for outlines or monthly figures carries one fewer field number than this figure. |
| `OPENET_CACHE_DAYS` | No | `30` | How many days OpenH2O reuses a stored OpenET answer that covers the same use area and dates. OpenH2O reads it only when `OPENET_MODE` is `api`. |
| `OPENET_MODE` | No | `fields` | With `fields`, OpenH2O asks OpenET for the crop ET and rain of OpenET's own fields. With `api`, OpenH2O asks OpenET for each use area's crop ET in a request of its own. With `gee`, OpenH2O reads the same crop ET from Google Earth Engine ([docs/earth-engine-tier-setup.md](docs/earth-engine-tier-setup.md)). <!-- defines: google_earth_engine -->Google Earth Engine is Google's service for analyzing satellite imagery. |
| `GEE_PROJECT`, `GEE_SERVICE_ACCOUNT_EMAIL`, `GEE_SERVICE_ACCOUNT_KEY_FILE` | For `OPENET_MODE=gee`, and for rain through `sync_precip_parcels` | empty | The Google Earth Engine project, its service account and the path to the account's key file. The compose file makes the `secrets/` folder readable inside the container at `/run/secrets` |
| `DATASYNC_MOCK_MODE` | No | `False` | Use sample data in place of the live public services |
| `HEALTH_DEMO_MODE` | No | `False` | Reports the data freshness check as passing, for a demonstration site restored from a stored copy every night. Keep it `False` on a site that keeps real records |
| `OPENH2O_BACKUP_STATUS_DIR` | No | `/backups` | The folder holding the backup records that Site health's Backup card reads. With Docker, leave the setting unset: the compose file mounts the checkout's `backups` folder at `/backups` |

### Sign-in with Google, feedback and visitor statistics

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `GOOGLE_OAUTH_CLIENT_ID` | No | empty | Google's client ID for this site, described after this table |
| `GOOGLE_OAUTH_CLIENT_SECRET` | No | empty | Google's client secret for this site, described after this table |
| `FEEDBACK_ENABLED` | No | `False` | Shows the feedback form on every page. Turn it on where someone will read the reports |
| `FEEDBACK_ENDPOINT` | No | empty | An address to send each stored report to as well. Blank keeps the reports on the site only |
| `FEEDBACK_MAX_ATTACHMENTS` | No | `5` | The most screenshots one report may carry |
| `FEEDBACK_MAX_ATTACHMENT_BYTES` | No | `8388608` | The largest screenshot, in bytes (8 MB) |
| `FEEDBACK_MAX_MESSAGE_CHARS` | No | `5000` | The longest message, in characters |
| `FEEDBACK_MAX_DIAGNOSTICS_BYTES` | No | `65536` | The largest block of browser details a report may carry, in bytes (64 KB) |
| `FEEDBACK_RATE_LIMIT_PER_HOUR` | No | `20` | The most reports one visitor may send in an hour |
| `UMAMI_SCRIPT_URL`, `UMAMI_WEBSITE_ID` | No | empty | Counts visitors with an Umami statistics server. Blank counts nothing |
| `CSP_EXTRA_ORIGINS` | No | empty | Extra addresses the site's pages may load scripts from and connect to. Caddy reads this setting. Add the Umami server's address when the two settings above are set |

Google sign-in needs three things: the client ID and client secret in `.env`, this
site's address in the Google account that issued those two values, and a switch on
the site itself.

The Google account's control panel, Google Cloud Console, has to list this site's
address among the addresses allowed to use the two values. That account usually
belongs to whoever runs the organization's email, so find out who that is before you
start. If the site's address is missing there, the **Continue with Google** button
still appears once the other two are in place, and it looks normal. When someone
clicks it, Google refuses with a redirect-URI error. If you cannot finish the Google side, leave the feature
off.

The switch is the setting `allow_google_oauth`, and it is off in a new installation.
The **Continue with Google** button on the sign-in and sign-up pages, and the pages
it leads to, appear only when the switch is on and the two values are set. With
either missing, no button appears, and the pages it would lead to answer "page not
found". Turn the switch on at `/admin/` under Core > Site configs: open the
organization's entry, tick **Allow Google sign-in** and save. The order of the steps
does not matter. You can tick the box now and add the values next week, or the
other way round, and nothing breaks or opens in between. To turn the feature off
later, untick the box and save.

Turning on Google sign-in can clear an existing OpenH2O password. Once it is on, a
person who already has an OpenH2O account and clicks **Continue with Google** signs
straight in to that account whenever Google confirms the same email address. If that
address has never been confirmed on this site, their OpenH2O password is *cleared*
on the way in, and from then on they sign in with Google. They keep their account
and their records, and nobody is locked out. If the address has been confirmed, the
password stays as it was.

Whether an address is confirmed depends on how the account was made and on
`ACCOUNT_EMAIL_VERIFICATION` (section 11). Accounts an administrator adds on the
Users page and the account `ensure_superuser` creates are confirmed when they are
made. An account made with `createsuperuser` stays unconfirmed whatever the setting
is. So does an account made by a person who signed up on a site whose
`ACCOUNT_EMAIL_VERIFICATION` is `none`. On a site with a mail server, the unset
setting becomes `mandatory`, so people who sign up there confirm their addresses.
Check the setting:

```bash
docker compose exec web python manage.py shell -c "from django.conf import settings; print(settings.ACCOUNT_EMAIL_VERIFICATION)"
```

If any account was made with `createsuperuser`, or the command prints `none` and
some accounts were made by sign-up, tell those people before you turn the switch
on, because nothing on screen warns them. If every account was added on the Users
page or by `ensure_superuser`, the switch changes nothing for anyone's password.

---

## 13. Troubleshooting

**A container will not start:**

```bash
docker compose logs <service-name>
# read the error message it ends on
```

**The database refuses connections:**

```bash
docker compose ps
# db should show "healthy"
# if not: docker compose logs db
```

<!-- defines: private_ip -->
**The log fills with refused requests addressed to a number in place of the site's
address.** On its own, this is no sign of an attack. Every computer on a network has
a numeric *IP address*, and some ranges of them, such as `192.168.…`, work only
inside one building or one provider's private network. A request addressed by number
is refused because the number is not in `ALLOWED_HOSTS`, and Django writes a line
about a disallowed host each time. Nothing needs fixing. If a tool you run yourself, such as a monitor, addresses the site by
number and should be let in, add its number to `ALLOWED_HOSTS` in `.env` and run
`docker compose up -d`. Do not add a number only to quiet the log.

<!-- defines: geospatial_libraries -->
**"GDAL library not found" or another map-library error:** GDAL, GEOS and PROJ are
open-source libraries that OpenH2O uses for its map work: parcel outlines, well
locations and distances. OpenH2O cannot start without them. The Docker build
installs all three, so inside Docker this error means the build went wrong: read
the first error in the build output. On an installation without Docker, install
them as [docs/INSTALL-WITHOUT-DOCKER.md](docs/INSTALL-WITHOUT-DOCKER.md) describes.

**Port 80 or 443 is already in use:**

```bash
sudo lsof -i :80
# stop the program holding the port, or change the ports in docker-compose.yml
```

**The migrations fail with "relation already exists":**

```bash
docker compose exec web python manage.py migrate --fake-initial
```

`--fake-initial` marks a first migration as applied when its tables already exist,
which happens when a database was restored or built by hand. Back up first.

<!-- defines: collectstatic -->
**The pages load without styling (404 on /static/):** the site's styling, scripts,
fonts and images are its *static files*. The website container gathers them into a
Docker volume at each start with `collectstatic`, and Caddy serves them from that
volume. Gather them again and restart Caddy:

```bash
docker compose exec web python manage.py collectstatic --noinput
docker compose restart caddy
```

**Rebuild from scratch. This deletes the database, so back it up first:**

```bash
docker compose down -v
docker compose up -d --build
docker compose exec web python manage.py seed_data
```

When the website container starts, it runs the migrations. The container also creates
the superuser if `.env` holds the two settings from section 7 and no account already
uses that email address. Otherwise create it with
`docker compose exec web python manage.py createsuperuser`.

**Check the settings for problems:**

```bash
docker compose exec web python manage.py check --deploy
```
