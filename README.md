# dvelop-public-documents

Delivers selected d.velop DMS documents to anonymous visitors through a stable link,

```
https://d3web.jade-hs.de/public/download?Q4=P000012345
```

and thereby replaces the discontinued SOAP-based portal tool. The service logs in to the DMS **REST API** with a
technical user, streams the PDF to the visitor, records simple usage statistics and redirects every other
path to the DMS web client.

| | |
|---|---|
| Stack | Python 3.13, Django 6.1 (minimal), gunicorn, httpx, WhiteNoise, SQLite, Bootstrap 5.3 (local) |
| Runtime | one hardened Docker container (non-root, read-only file system, no capabilities) |
| Behind | a TLS-terminating reverse proxy (e.g. Nginx Proxy Manager) |

Source code and issue tracker: <https://github.com/scinnod/dvelop-public-documents>

[![CI](https://github.com/scinnod/dvelop-public-documents/actions/workflows/ci.yml/badge.svg)](https://github.com/scinnod/dvelop-public-documents/actions/workflows/ci.yml)

> **Trademark notice:** d.velop is a trademark of d.velop AG. This is an independent, community project for the
> d.velop DMS REST API. It is not affiliated with, endorsed by or supported by d.velop AG.

## Behaviour

| Request | Result |
|---|---|
| `GET /public/download?Q4=<id>` (also `/public/download/?…`) | Document id validated → fetched from DMS (`…/v/current/b/main/c`, else generated PDF `…/b/p1/c`) → streamed as `application/pdf` (`Content-Disposition: attachment` like the legacy portal; configurable). |
| `GET /public/download/<id>` (with `READABLE_DOWNLOAD_URLS=true`) | Same as above, readable form of the same view for links shared from now on. Only ids matching `DOCUMENT_ID_PATTERN` are served this way; every other path is redirected to the DMS as usual. |
| `GET /public/link` | Form for link creators: builds the public link (readable form if enabled, otherwise the legacy `?Q4=` form) and checks whether the document is currently available (file name, size). The check is protected exactly like a download (same rate limits, allow-list, concurrency) and is logged in the statistics as a link check (shown separately, without distorting the download figures). Access via `LINK_TOOL_ACCESS`: `off` (default) / `internal` (only `LINK_ALLOWED_IPS`) / `public`. |
| invalid id | 400 page, DMS is not contacted |
| unknown / not permitted / not a PDF | 404 page (reason only in the log) |
| DMS down, login fails | 503 page with `Retry-After` |
| too many requests / downloads | 429 page with `Retry-After` |
| `GET /public/status/` | Statistics (downloads today, daily average, success rate, top documents, DMS session state); password protected, disabled unless `STATUS_PASSWORD` is set |
| `GET /public/health` | Liveness probe for Docker |
| anything else | redirect to the DMS (`DMS_BASE_URL`, e.g. `https://dms.jade-hs.de`) keeping path and query |

Per request that reaches the DMS one row is stored: time, document id, outcome, blob, DMS status/time, size, referrer (full by default,
configurable), optional masked IP. Rows older than `LOG_RETENTION_DAYS` are purged automatically on ordinary requests.

Behind a reverse proxy the service is addressed over a shared Docker network. [django-auth-stack](https://github.com/scinnod/django-auth-stack)
(nginx + Keycloak, same author) is a recommended, optional choice; see `docs/operations.md`, section 4.

## Quick start

```bash
cp .env.example .env && chmod 600 .env
$EDITOR .env                           # at least DMS_API_KEY, ALLOWED_HOSTS, STATUS_PASSWORD
cp /path/to/logo.png branding/logo.png # optional
docker compose up -d --build
curl -I "http://127.0.0.1:8000/public/download?Q4=P000012345" -H "Host: d3web.jade-hs.de"
```

The Django secret key is generated on first start (volume `dvelop_public_documents_secrets`); the statistics database lives in
volume `dvelop_public_documents_data`. Details, reverse proxy settings and the cut-over from the legacy tool:
**[docs/operations.md](docs/operations.md)**.

## Documentation

| Document | Content |
|---|---|
| [docs/operations.md](docs/operations.md) | DMS preparation (technical user, API key), deployment, reverse proxy, cut-over, status page, maintenance, troubleshooting |
| [docs/configuration.md](docs/configuration.md) | every environment variable |
| [docs/security.md](docs/security.md) | features, architecture, controls, residual risks, GDPR notes and deployment checklist (English, for IT operations) |
| [docs/development.md](docs/development.md) | code layout, request flow, tests, dependency management, design decisions |
| [CHANGELOG.md](CHANGELOG.md) | changes |

## Important: what is "public"?

The service cannot decide which documents are public. **Any document the technical user can read can be
retrieved by anyone who knows its id** – and ids like `P000012345` are guessable. Give the technical user read access to
the public documents only (see operations guide, section 2); optionally add `DOCUMENT_ALLOWLIST_FILE`.

## d.velop API

The service uses the IdentityProvider and DMS app REST APIs; see the [d.velop developer documentation](https://help.d-velop.de/dev/documentation/) and `docs/development.md` for the exact calls.

## Tests

```bash
cd app && ../.venv/bin/python manage.py test --settings=config.test_settings
```

The tests run without network access against a fake DMS (login, sessions, `main`/`p1` blobs, error cases) and cover
validation, delivery, logging/purging, rate limiting, redirects, status page and headers (`docs/development.md`).

## Licence

Copyright 2026 David Kleinhans, Jade Hochschule (Jade University of Applied Sciences).
Licensed under the [Apache License, Version 2.0](LICENSE); see [NOTICE](NOTICE) for third-party components
(Bootstrap, MIT).

## Continuous integration

`.github/workflows/ci.yml` runs on every push and pull request on GitHub: ruff (lint + format check), the test suite,
a check that no migration is missing, `pip-audit` on the locked dependencies and a Docker image build.
