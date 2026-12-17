# Changelog

## 1.0.0 – unreleased

- New, readable URL form `GET /public/download/<document id>` as a complement to the legacy `?Q4=` form, for links
  shared from now on. Opt-in via `READABLE_DOWNLOAD_URLS` (default off = only the legacy URL); both forms use the
  same view, validation, allow-list, rate limits and statistics log. Ids that do not match `DOCUMENT_ID_PATTERN`
  are redirected to the DMS web client like any other path.
- New link tool `GET /public/link`: a form that builds the public link for a document id (readable form if enabled,
  otherwise the legacy form) and checks whether the document is currently available, showing file name, size and
  type plus a button to copy the link to the clipboard (self-hosted script and icon, no external resources).
  The check contacts the DMS exactly like a download and shares its rate-limit budget, allow-list and
  concurrency caps; every check that reaches the DMS is logged like a download, marked as link check (new
  `origin` field + migration), so probing document ids stays visible. The status page counts link checks
  separately and its download figures stay unaffected (the figure is only shown while the tool is enabled).
  Access is configured with `LINK_TOOL_ACCESS`:
  `off` (default), `internal` (only `LINK_ALLOWED_IPS` client addresses/networks) or `public`.
- Start-up check `publicdocs.E009`: `DOCUMENT_ID_PATTERN` must not match an empty document id; `publicdocs.E010`:
  `LINK_TOOL_ACCESS=internal` requires `LINK_ALLOWED_IPS`.

- Security hardening after review: status page only over HTTPS (403 without challenge otherwise, `STATUS_ALLOW_HTTP` for
  tests), password ≥ 16 characters, lock-out after repeated wrong passwords; per-client limit evaluated before the global
  one (junk can no longer starve other visitors); `TRUSTED_PROXY_COUNT` defaults to 0, `X-Forwarded-*` entries with ports
  handled, start-up warning for risky combinations; concurrency and duration caps for downloads; rolling `LOG_MAX_ROWS`
  with early purge (failed requests are dropped first); IPv6 rate-limit buckets /56 and larger cache; start-up checks for
  permissive `DOCUMENT_ID_PATTERN`, `ALLOWED_HOSTS=*` and placeholder repository id; real identifiers replaced by placeholders.
- Bootstrap CSS updated to 5.3.9.
- `BRANDING_LANGUAGE` (default `de`, validated) sets the language attribute of the configured texts.
- Pages are marked `lang="de"` (English parts and the status page `lang="en"`), so browsers no longer offer to translate the German pages.
- Theme CSS rendered once and logo/theme URLs versioned: browsers cache them for a year, a replaced logo is picked up without restart.
- Optional `STATUS_ALLOWED_IPS` restricts the status page (only) to given client addresses/networks.
- Container log now records completed, cut-off and aborted transfers with byte counts.
- Deployment guide for django-auth-stack as optional reverse proxy; `docker-compose.override.yml.example` reworked for shared proxy networks.
- Added `docs/security.md`: feature list, architecture, controls, residual risks and deployment checklist.
- Source link in the page footer (`SOURCE_URL`), README and NOTICE; repository moved to github.com/scinnod/dvelop-public-documents.
- Project renamed to `dvelop-public-documents` (image, container, service and volume names, user agent); trademark notice added.
- Single configuration file: `.env` in the project root (template `.env.example`) – used by docker compose for the
  port mapping (`HTTP_PORT`, `BIND_ADDRESS`) and passed to the container; replaces `env/dms_proxy.env`.
- Licensed under Apache-2.0 (David Kleinhans, Jade Hochschule); NOTICE added.
- Referrer is stored in full by default (`LOG_REFERRER=full`); `path`, `origin`, `none` remain available.
- Configurable institution name and footer link labels (`INSTITUTION_NAME`, `IMPRINT_LABEL`, `PRIVACY_LABEL`).
- GitHub Actions workflow (lint, tests, migration check, pip-audit, image build).

- Initial implementation: `/public/download?Q4=<id>` relay via the d.velop REST API (IdentityProvider API key
  → session → `b/main/c`, fallback `b/p1/c`), catch-all redirect to the DMS, statistics log with retention,
  status page, per-IP/global rate limiting, Bootstrap 5.3 pages with configurable colour and logo,
  hardened Docker image and compose setup, documentation and tests.
