# Development guide

## Layout

```
.
├── docker-compose.yml                 volumes, hardening, env file
├── docker-compose.override.yml.example   optional: join a reverse proxy's Docker network (no published port)
├── .env.example                       the one configuration file (copy to .env; Jade values)
├── branding/                          read-only mount: logo, optional allow-list / CA file
├── docs/                              this documentation
└── app/
    ├── Dockerfile  entrypoint.sh  healthcheck.py
    ├── requirements.in / .txt         direct deps / fully pinned, hashed lock file
    ├── requirements-dev.txt           ruff, pip-audit
    ├── pyproject.toml                 ruff configuration
    ├── config/                        settings (env driven), urls, wsgi, test_settings
    └── publicdocs/
        ├── dms.py          d.velop client: login/session cache, blob download, error mapping
        ├── views.py        download (legacy ?Q4= and readable /<id> form), link tool, status, health, logo, theme.css, catch-all redirect, error pages
        ├── downloads.py    caps on concurrent downloads and download duration
        ├── logbook.py      writing/purging (retention + rolling row limit) the log, statistics for the status page
        ├── netutils.py     client IP from X-Forwarded-For, IP masking, Referer handling
        ├── theme.py        colour palette and cached theme CSS from PRIMARY_COLOR, logo file lookup (both with a cache-busting version)
        ├── models.py       DownloadLog (the only table)
        ├── middleware.py   Host header validation
        ├── apps.py         start-up configuration checks (manage.py check)
        ├── templates/ static/   Bootstrap 5.3 (vendored), app.css, templates
        └── tests/          see below
```

## Request flow (`/public/download?Q4=<id>`)

Both URL forms of the download (`?Q4=` and, with `READABLE_DOWNLOAD_URLS`, `/public/download/<id>`)
end up in the same view code; the route for the readable form embeds `DOCUMENT_ID_PATTERN`, so ids
that do not match are redirected to the DMS like any other path instead of being served.

1. Only `GET`; per-client `django-ratelimit` counter (client IP from `netutils.client_ip`).
2. `Q4` exactly once and a *full* match of `DOCUMENT_ID_PATTERN` → else 400, **no DMS call, no DB row**.
3. Optional allow-list; then the global counter (only valid, not-yet-limited requests count) and the download slot (`downloads.gate`).
4. `DmsClient.fetch(id)`: ensures a session (API key → `GET /identityprovider/login` → `authSessionId`, cached until shortly
   before `expire`; one re-login on 401/redirect), then tries the blobs of `DMS_BLOB_ORDER`
   (`/dms/r/<repo>/o2/<id>/v/current/b/<main|p1>/c`). First blob with 200 **and** an allowed content type wins.
   403/404 → next blob; other statuses or network errors → `UpstreamUnavailable`.
5. Outcome → one `DownloadLog` row (+ hourly opportunistic purge) → response: stream (`DocumentStream` is the iterator;
   Django closes the upstream response), 404 page (not found / forbidden / unsupported) or 503 page.

Everything else is the catch-all redirect in `urls.py` (must stay the last pattern).

The link tool (`/public/link`, `views.link_builder`) is a GET form that builds the public link for an entered
document id and checks availability. `LINK_TOOL_ACCESS` gates who may use it (`off` = 404, default; `internal` =
only clients in `LINK_ALLOWED_IPS`, outsiders get the 404 before any counter or DMS contact; `public` = everyone).
The check runs `DmsClient.fetch()` exactly like a download (including
allow-list, global rate limit and a concurrency slot, which is released immediately after the metadata has
been read), and it uses the *same* per-client and global rate-limit groups as the download – so checks and
downloads share one budget and the tool cannot be used to multiply DMS requests. Every check that reaches the
DMS is written to `DownloadLog` with `origin="check"`; `compute_statistics` keeps the download figures separate
and reports the link checks of the last 24 h as their own figure on the status page.

## d.velop API references

The service uses only two parts of the d.velop REST API. Documentation (d.velop developer portal):

| Topic | Link |
|---|---|
| API overview | <https://help.d-velop.de/dev/documentation/> |
| IdentityProvider app (API key → `AuthSessionId`, `/identityprovider/login`) | <https://help.d-velop.de/dev/documentation/identityprovider> |
| DMS app (`…/o2/<id>/v/current/b/main/c` = `mainblobcontent`, `…/b/p1/c` = `pdfblobcontent`) | <https://help.d-velop.de/dev/documentation/documentapp-api-definition> |

The implementation is in `app/publicdocs/dms.py`; its module docstring repeats the exact requests. If a d.velop update changes
the API, adjust that file and the fake DMS in `app/publicdocs/tests/helpers.py` together.

## Local setup

```bash
python3 -m venv .venv                  # a .venv already exists in the project directory
.venv/bin/pip install -r app/requirements.txt -r app/requirements-dev.txt
```

Run against a real or fake DMS without Docker (DEBUG allows http and creates a throw-away secret key):

```bash
cd app
set -a; . ../.env; set +a                         # or export the variables by hand
export DEBUG=true ALLOWED_HOSTS=localhost,127.0.0.1 DATABASE_PATH=/tmp/dvelop_public_documents.sqlite3 LOGO_PATH=./logo.png
../.venv/bin/python manage.py migrate
../.venv/bin/python manage.py runserver 127.0.0.1:8000
```

## Tests and quality gates

```bash
cd app
../.venv/bin/python manage.py test --settings=config.test_settings     # all tests (~0.2 s, no network)
../.venv/bin/ruff check . && ../.venv/bin/ruff format --check .
../.venv/bin/pip-audit -r requirements.txt --disable-pip                # known vulnerabilities
```

`config/test_settings.py` pins every relevant environment variable, so tests do not depend on the shell.
The same checks (plus a missing-migration check and an image build) run on GitHub for every push and pull request:
`.github/workflows/ci.yml`.
The DMS is replaced by `publicdocs/tests/helpers.py::FakeDms` (an `httpx.MockTransport`), which models the
IdentityProvider login, session validation, `main`/`p1` blobs and error statuses. What is covered:

| File | Covers |
|---|---|
| `test_dms.py` | login (API key / basic), session reuse, renewal, forced re-login, login back-off, main→p1 fallback, 403/404/5xx/network mapping, content-type filtering, file-name sanitising |
| `test_views.py` | delivery headers, logging (+IP masking, referrer), invalid/manipulated ids, allow-list, per-IP and global rate limit incl. forged `X-Forwarded-For` and junk-flood fairness, concurrency/duration caps, retention and rolling row-limit purge, redirects (query, open-redirect attempts, methods), readable URL form (opt-in, shared budget, non-matching ids redirected), link tool (form, availability check, shared rate-limit budget, allow-list, slot release), status page (HTTPS-only, password, lock-out) and statistics, health, theme colour, logo, security headers |
| `test_checks.py` | start-up configuration checks (password length, placeholder, `*` host, permissive id pattern, proxy warning) |
| `test_netutils.py` | trusted-proxy IP selection and `X-Forwarded-Proto`, masking, referrer modes (full/path/origin/none) |

When you change behaviour, add a test next to the closest existing one; keep the DMS fake in sync with what
the real API does (see `docs/security.md` before relaxing any validation).

## Dependencies

`requirements.in` lists direct dependencies; `requirements.txt` is the hashed lock file used by the Docker build
(`pip install --require-hashes`). Regenerate after changing the `.in` file or to upgrade:

```bash
.venv/bin/pip install pip-tools
.venv/bin/pip-compile --generate-hashes --strip-extras --upgrade -o app/requirements.txt app/requirements.in
```

Then run tests and `pip-audit`, rebuild the image.

Support horizons (check again at <https://www.djangoproject.com/download/> and <https://www.debian.org/releases/>):

| Component | Version | Security fixes until |
|---|---|---|
| Django | 6.1 (non-LTS, pinned `<6.2` in `requirements.in`) | December 2027 |
| Django | 6.2 LTS (planned April 2027) | April 2030 – **upgrade target**: raise the pin to `<6.3`, run tests |
| Base image | Debian 13 "trixie" (`python:3.13-slim-trixie`) | August 2028 (LTS June 2030) |

## Design decisions

- **Django, but stripped down.** A plain WSGI micro-framework would also do, Django was chosen for its security
  track record (host validation, CSP middleware, template auto-escaping, clickjacking/nosniff headers), the ORM +
  migrations for the log table, a good test client, and because the maintainers know it. Auth, sessions, admin,
  CSRF and messages are deliberately not installed.
- **SQLite** (WAL) in a volume is sufficient for the expected load (one short insert per download). To use PostgreSQL,
  change `DATABASES` and add a driver to the requirements.
- **One gunicorn worker, many threads.** DMS session cache, login back-off and rate-limit counters live in process
  memory (`LocMemCache`). More workers would multiply the rate limits and logins. Downloads are I/O bound, so threads
  scale well enough. If you must scale out, use a shared cache (Redis) for `django-ratelimit` first.
- **Streaming relay**, no temporary files: memory use is independent of document size.
- **Fixed URL structure.** All service-owned paths live under `/public/`; the DMS owns everything else, so the
  catch-all redirect never shadows a service path (it must stay the last pattern in `config/urls.py`).
- **Statistics log contains only requests that reached the DMS.** Invalid and rate-limited requests are only
  visible in the container log; this keeps the database immune to flooding.
- **Theme CSS and logo caching (in Django, deliberately not in WhiteNoise or the entrypoint).** `/public/theme.css` is rendered once
  per colour (`functools.cache` in `theme.py`); the logo is looked up with one `stat()` per page render. Both URLs carry a version
  (`?v=<hash of the CSS>` / `?v=<mtime-size of the logo>`), and a request with the matching `v` gets
  `Cache-Control: public, max-age=31536000, immutable`; without or with a wrong `v` only five minutes. Changing the colour (restart)
  or replacing the logo (no restart) therefore changes the URL and browsers refetch at once. Generating the files at container
  start (entrypoint) and serving them with WhiteNoise would also work, but needs a writable directory in the read-only container,
  hides the logic in a shell script and would require a restart for every logo change. Do not move this logic into the
  entrypoint without documenting it here and in the code. Bootstrap and `app.css` are WhiteNoise static
  files with hashed names and long cache lifetimes anyway.
- **Static files:** Bootstrap 5.3.9 CSS is vendored in `publicdocs/static/publicdocs/vendor/bootstrap` (MIT licence file
  included; the source-map comment was removed so that `collectstatic` succeeds). The theme colour is generated by
  `/public/theme.css` from `PRIMARY_COLOR`, so no inline styles are needed and the CSP stays strict.

## Extending

- **Another public path:** add a view in `views.py` and a `path()` *before* the catch-all in `config/urls.py`.
- **Different DMS blob / metadata:** extend `DmsClient` (`_blob_url`, `fetch`) and the fake in `tests/helpers.py`.
- **More statistics:** add aggregates in `logbook.compute_statistics` and render them in `status.html`.
- **Schema changes:** edit `models.py`, `python manage.py makemigrations publicdocs`, commit the migration.
- **Texts:** error texts (German/English) are in `views.ERROR_TEXTS`; the footer labels in `base.html`.
