# Configuration reference

All settings live in **one file, `.env`, in the project root** (template: `.env.example`; copy it and edit the copy,
which is git-ignored so updates of the repository never touch it). Docker Compose reads it for the port mapping and
passes it to the container as environment variables. Invalid values stop the container at start-up
with a message (`manage.py check` runs in the entrypoint). After any change run `docker compose up -d`.

Defaults are shown in the last column; **bold** variables have no default and are required.

## Service

| Variable | Meaning | Default |
|---|---|---|
| **`ALLOWED_HOSTS`** | Host name(s) this service answers for (comma separated). Requests with other `Host` headers get HTTP 400. Must **not** contain the host of `REDIRECT_BASE_URL`. | – |
| `TIME_ZONE` | Time zone for "today" on the status page. | `Europe/Berlin` |
| `LOG_LEVEL` | `debug`, `info`, `warning`, `error` (stdout). | `info` |
| `HSTS_SECONDS` | Sends `Strict-Transport-Security`. Usually left `0` because the TLS-terminating proxy sets it. | `0` |
| `DEBUG` | Development only. Never `true` in production. | `false` |
| `SECRET_KEY_FILE` / `SECRET_KEY` | Django secret key. In Docker it is generated into the `secrets` volume on first start; nothing to configure. | – |
| `DATABASE_PATH` | SQLite file. Fixed to `/data/db.sqlite3` by `docker-compose.yml`. | `app/data/db.sqlite3` |

## d.velop DMS

| Variable | Meaning | Default |
|---|---|---|
| **`DMS_BASE_URL`** | Base URL of the DMS (https; http only with `DEBUG`). | – |
| **`DMS_REPOSITORY_ID`** | Repository id from `/dms/r/<id>/…` URLs. | – |
| `DMS_API_KEY` | API key of the technical user (IdentityProvider app). Preferred. | – |
| `DMS_USERNAME`, `DMS_PASSWORD` | Alternative: HTTP Basic login of the technical user. One of the two methods is required. | – |
| `DMS_VERIFY_TLS` | Verify the DMS certificate. Only disable for tests. | `true` |
| `DMS_CA_BUNDLE` | PEM file with an internal CA (path inside the container, e.g. below `/branding`). | – |
| `DMS_CONNECT_TIMEOUT`, `DMS_READ_TIMEOUT` | Seconds. | `5`, `30` |
| `DMS_BLOB_ORDER` | Blobs tried in order: `main` (original file), `p1` (generated PDF). | `main,p1` |

## Delivery

| Variable | Meaning | Default |
|---|---|---|
| `DOCUMENT_ID_PATTERN` | Regular expression the `Q4` value (and the `<id>` path segment of the readable URL form) must match completely. Everything else is rejected with HTTP 400 *before* the DMS is contacted. Patterns that would accept an empty id or `.`, `/`, `%`, `?`, `#`, spaces, line breaks or non-ASCII digits (`\d`!) stop the container at start-up; write `[0-9]`. | `[A-Z]{1,2}[0-9]{6,12}` |
| `READABLE_DOWNLOAD_URLS` | Additionally accept `GET /public/download/<id>` (readable form) next to the legacy `GET /public/download?Q4=<id>` – same view, validation, rate limits, allow-list and log. Only ids that fully match `DOCUMENT_ID_PATTERN` are served this way; any other path is redirected to the DMS web client as before. Intended for links created from now on; existing `?Q4=` links keep working either way. | `false` |
| `DOCUMENT_ALLOWLIST_FILE` | Optional file with one document id per line (`#` comments). When set, only these ids are served; if the file is unreadable nothing is served. Re-read when the file changes. Also applies to the link tool. | – |
| `ALLOWED_CONTENT_TYPES` | Content types that may be delivered. Other types are treated as "not available". | `application/pdf` |
| `CONTENT_DISPOSITION` | `attachment` (download, as the legacy portal) or `inline`. | `attachment` |
| `CACHE_MAX_AGE` | `Cache-Control: public, max-age=…` of delivered files; `0` = `no-cache`. Note: a withdrawn document may stay visible this long in caches. | `60` |
| `REDIRECT_BASE_URL` | Target for every other path (path and query are kept). **Normally not set:** the DMS is configured once (`DMS_BASE_URL`) and is also the redirect target. Set it only if the redirect must differ from the API address (e.g. API over an internal address). | `DMS_BASE_URL` |
| `REDIRECT_PERMANENT` | `true` = 301/308 instead of 302/307. Switch on once the setup is final. | `false` |

## Protection

| Variable | Meaning | Default |
|---|---|---|
| `TRUSTED_PROXY_COUNT` | Number of reverse proxies in front that set `X-Forwarded-For` / `X-Forwarded-Proto`. The n-th entry from the right is used (entries further left are client-controlled and ignored). `0` = trust no header, use the TCP peer. **Must match your setup:** too low and all visitors share the proxy's address (one rate-limit bucket); too high (e.g. `1` while the port is reachable without proxy) and clients can forge their address and bypass the per-IP limits. The code default is the fail-safe `0`; `.env.example` sets `1` for the normal proxy setup. A start-up warning appears for `>0` with a published port. | `0` |
| `RATE_LIMIT_PER_IP` | Per client address (IPv6 per /56), `<count>/<period>` with `s`,`m`,`h`,`d`. Counts every request to `/public/download` (both URL forms) and every availability check via `/public/link`. | `60/m` |
| `RATE_LIMIT_GLOBAL` | All clients together – protects the DMS. Only counts requests with a valid id that were not already limited per client, so one client cannot use up the budget by sending junk. | `600/m` |
| `MAX_CONCURRENT_DOWNLOADS` | Downloads streamed at the same time (all clients). Must stay below the gunicorn thread count (16) so that status, health and redirects remain available. | `12` |
| `MAX_CONCURRENT_PER_IP` | Simultaneous downloads per client (IPv6 per /64). | `3` |
| `DOWNLOAD_MAX_SECONDS` | A download running longer is cut off (protects against clients that read very slowly). The only size-related limit of this service: raise it if large documents must reach slow connections. Cut-off, aborted and completed transfers are written to the container log (`download doc=… incomplete: N of M bytes` / `completed bytes=N`), not to the statistics database. | `300` |

## Statistics log

| Variable | Meaning | Default |
|---|---|---|
| `LOG_RETENTION_DAYS` | Rows older than this are deleted (hourly or after 500 new rows, on regular requests; also `manage.py purge_logs`). | `365` |
| `LOG_MAX_ROWS` | Rolling limit. When exceeded, the oldest rows are deleted until the limit is met; rows of failed requests (unknown id, DMS error, …) go first, so a flood of invented ids does not push out the delivery statistics. Bounds the database size. | `200000` |
| `LOG_IP_ENABLED` | Store the client address (always masked). | `false` |
| `LOG_IPV4_PREFIX`, `LOG_IPV6_PREFIX` | Bits kept when masking. `24` turns `198.51.100.77` into `198.51.100.0`; `32`/`128` store the full address. | `24`, `48` |
| `LOG_REFERRER` | `full` (the `Referer` header as sent; only control characters removed, max. 2048 characters), `path` (without query string/fragment/credentials), `origin` (scheme+host) or `none`. Which `Referer` a browser sends at all is decided by the browser and the referring page's referrer policy. | `full` |

What is stored per request that reached the DMS: time, document id, outcome, origin (download or link tool
check), blob (`main`/`p1`),
DMS HTTP status, DMS response time, size (if announced), referrer (per `LOG_REFERRER`), masked IP (optional).
Not stored: user agent, cookies, full IP (unless prefix is 32/128), invalid or rate-limited requests.
Note that a full referrer URL can contain query parameters of the referring page; keep this in mind for the data protection documentation.

## Link tool

`/public/link` is a form for link creators: enter a document id, get the public link (readable form if
`READABLE_DOWNLOAD_URLS` is on, otherwise the legacy `?Q4=` form) and a check whether the document is currently
available (file name, size, type), with a button to copy the link to the clipboard. The check contacts the DMS
like a download would, uses the same rate-limit groups and budget, honours `DOCUMENT_ALLOWLIST_FILE` and takes a
concurrency slot while it runs. Every check that reaches the DMS is logged like a download, marked as a link
check (`origin`), so probing document ids stays visible; the status page counts the checks separately and keeps
the download figures clean (the "Link checks" figure appears only while the tool is enabled).

| Variable | Meaning | Default |
|---|---|---|
| `LINK_TOOL_ACCESS` | Who may use the tool: `off` = disabled (same 404 as an unknown page), `internal` = only clients in `LINK_ALLOWED_IPS`, `public` = everyone. | `off` |
| `LINK_ALLOWED_IPS` | Comma separated IP addresses or CIDR networks (IPv4/IPv6) for `internal` mode. Others get the same 404 as when the tool is off, before any counter or DMS contact - so outsiders cannot lock the tool for you. Invalid entries stop the start; `internal` without this list stops the start as well. Relies on the client address derived with `TRUSTED_PROXY_COUNT`. | – |

## Status page

| Variable | Meaning | Default |
|---|---|---|
| `STATUS_PASSWORD` | Password for `/public/status/` (HTTP Basic, any user name). **Empty = page disabled (404).** At least 16 characters, otherwise the container refuses to start. After 10 wrong attempts from one address (or 30 from anywhere) within 15 minutes the page is locked for everybody for the rest of that window. | – |
| `STATUS_ALLOW_HTTP` | The page is only served over HTTPS as reported by the proxy (`X-Forwarded-Proto`, needs `TRUSTED_PROXY_COUNT` ≥ 1); over plain HTTP it answers 403 **without** asking for a password, so browsers never send it unencrypted. `true` disables this check – tests only. | `false` |
| `STATUS_ALLOWED_IPS` | Optional restriction of **the status page only** (never downloads, health, logo or redirects): comma separated IP addresses or CIDR networks (IPv4/IPv6). Other clients get the same 404 as when the page is disabled, and they reach neither the rate-limit/lock-out counters nor the password check – so outsiders cannot lock the page for you. Invalid entries stop the start. Relies on the client address derived with `TRUSTED_PROXY_COUNT`: if that is too low, all visitors look like the proxy and the page is locked for everybody; if it is too high, addresses can be forged. Empty = no restriction. | – |
| `STATUS_WINDOW_DAYS` | Window for the average and top-document list. | `30` |

## Appearance

| Variable | Meaning | Default |
|---|---|---|
| `BRANDING_LANGUAGE` | Language of the configured texts (`SITE_NAME`, `INSTITUTION_NAME`, footer labels), only used for the `lang` attribute. A language tag: 2–3 letters, optional 4-letter script and 2-letter or 3-digit region (`de`, `en-GB`, `zh-Hant-TW`, `es-419`); anything else stops the start. | `de` |
| `SITE_NAME` | Application name: page title and header. | `Public documents` |
| `INSTITUTION_NAME` | Institution name in the footer. | `SITE_NAME` |
| `PRIMARY_COLOR` | 6-digit hex colour, `#` optional. Drives headings, links, buttons; text colour on it is chosen for contrast. | `0d6efd` |
| `LOGO_PATH` | Logo file inside the container (png, jpg, gif, webp, svg; ≤ 2 MB). Missing file = no logo. The file may be replaced while the service runs. | `/branding/logo.png` |
| `IMPRINT_URL`, `IMPRINT_LABEL` | Footer link to the imprint (shown only if the URL is set) and its text. | –, `Impressum` |
| `PRIVACY_URL`, `PRIVACY_LABEL` | Footer link to the privacy notice and its text. | –, `Datenschutz` |
| `CONTACT_EMAIL` | Optional contact address in the footer. | – |
| `SOURCE_URL` | Link to the source code, shown in the footer of every page (including the status page). Empty hides it; forks can point to their own repository. | `https://github.com/scinnod/dvelop-public-documents` |

The error page texts (German and English) are not configurable via the environment; see `views.ERROR_TEXTS`.
Language markup: pages are marked `lang="de"` (German is the main language of the built-in texts); the English half of the error
pages and the "Powered by" line carry `lang="en"`, and the status page is `lang="en"`. The texts configured here (site name,
institution, footer labels) carry `BRANDING_LANGUAGE`. Browsers use this markup to decide whether to offer a translation.

## Network and container runtime

| Variable | Meaning | Default |
|---|---|---|
| `HTTP_PORT` | Port on the Docker host. | `8000` |
| `BIND_ADDRESS` | Host interface the port is published on: `127.0.0.1` = only the host itself (reverse proxy on the same host), `0.0.0.0` = reachable from the network over plain HTTP (testing without a proxy; then also set `TRUSTED_PROXY_COUNT=0`, and `STATUS_ALLOW_HTTP=true` if you want to open the status page). | `127.0.0.1` |
| `GUNICORN_THREADS`, `GUNICORN_TIMEOUT` | Thread count of the single worker; request timeout. | `16`, `120` |

## Example: Jade Hochschule

The shipped `.env.example` contains neutral placeholder values. The values used at Jade Hochschule (as an example for a
real installation):

```
ALLOWED_HOSTS=d3web.jade-hs.de
DMS_BASE_URL=https://dms.jade-hs.de
TRUSTED_PROXY_COUNT=1
SITE_NAME="Jade Hochschule - Öffentliche Dokumente"
INSTITUTION_NAME="Jade Hochschule Wilhelmshaven/Oldenburg/Elsfleth"
PRIMARY_COLOR=e30613            # Jade-Rot (Design Manual 2021: RGB 227/6/19)
IMPRINT_URL=https://www.jade-hs.de/impressum/
PRIVACY_URL=https://www.jade-hs.de/datenschutz/
```
