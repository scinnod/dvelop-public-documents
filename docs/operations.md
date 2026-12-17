# Operations guide

## 1. Prerequisites

- Docker Engine + Compose v2 on a host that can reach `https://dms.jade-hs.de` (or an internal DMS address).
- A reverse proxy that terminates TLS for the public host name (e.g. Nginx Proxy Manager).
- A **technical user** in d.velop with an API key (see 2).

## 2. Prepare the DMS side

1. **Technical user** – create a dedicated user (e.g. `svc-public-download`) in the d.velop user management.
2. **Permissions (the most important security decision).** Anyone who knows or guesses a document id can ask
   this service for it, and the service fetches it with the technical user's rights. Therefore the user
   must have **read access to exactly the documents that are meant to be public – and nothing else**
   (document type / category / ACL / status based rule in d.3). Check that the user's rights include
   *exporting the original file*; otherwise only the PDF rendition (`p1`) can be delivered.
3. **API key** – IdentityProvider app → API keys → create a key for that user. Store it in `.env`.
4. Optional defence in depth: `DOCUMENT_ALLOWLIST_FILE` (see `docs/configuration.md`).

### Optional: check the DMS access manually

**This is not required for normal operation.** The service logs in by itself, and a failed login shows up as `DMS login failed`
in the container log and on the status page. The manual check is useful in three cases: to test the API key before the first
start, to look up the repository id, and to analyse why a particular document is not delivered.

Run it in the project directory; the values come from your `.env`. They are read with `grep` instead of sourcing the file,
so special characters in passwords are not interpreted by the shell. If a variable appears several times, the last entry
wins (`tail -n1`), as when Docker Compose loads the file. API reference: <https://help.d-velop.de/dev/documentation/>.

```bash
env_value() { grep "^$1=" .env | tail -n1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//"; }
DMS_BASE_URL=$(env_value DMS_BASE_URL)
DMS_REPOSITORY_ID=$(env_value DMS_REPOSITORY_ID)
DMS_API_KEY=$(env_value DMS_API_KEY)
DOC_ID=P000012345                      # a document the technical user may read

# 1. Log in: exchange the API key for a session id
curl -s -H "Authorization: Bearer $DMS_API_KEY" -H "Accept: application/json" \
     "$DMS_BASE_URL/identityprovider/login"
# -> {"authSessionId":"…","expire":"…"}      (HTTP 401 / empty: wrong or revoked API key)

# 2. Copy the session id from the answer into a variable (valid until "expire"; the service does this automatically)
SESSION_ID=<authSessionId from step 1>

# Repository id unknown? List the repositories (the "id" of the right one is DMS_REPOSITORY_ID; it is also the
# UUID in every DMS link: .../dms/r/<id>/o2/<document>):
curl -s -H "Authorization: Bearer $SESSION_ID" -H "Accept: application/hal+json" "$DMS_BASE_URL/dms/r"
# -> {"repositories":[{"id":"…","name":"…"}, …]}

# 3. Download the document (main file; use .../b/p1/c for the generated PDF rendition)
curl -s -D - -o /tmp/test.pdf -H "Authorization: Bearer $SESSION_ID" \
     "$DMS_BASE_URL/dms/r/$DMS_REPOSITORY_ID/o2/$DOC_ID/v/current/b/main/c"
# HTTP 200 + Content-Type: application/pdf = fine; 403/404 = no right / no such document
```

To do step 2 automatically, replace it with:
`SESSION_ID=$(curl -s -H "Authorization: Bearer $DMS_API_KEY" -H "Accept: application/json" "$DMS_BASE_URL/identityprovider/login" | python3 -c 'import sys,json; print({k.lower():v for k,v in json.load(sys.stdin).items()}["authsessionid"])')`.
The `p1` rendition only exists for non-PDF originals. Do not paste the API key or session id into tickets or chats.

## 3. Install and start

```bash
cp .env.example .env
chmod 600 .env
$EDITOR .env                         # DMS_API_KEY, ALLOWED_HOSTS, STATUS_PASSWORD, …
cp /path/to/logo.png branding/logo.png   # optional
docker compose up -d --build
docker compose logs -f
```

`docker compose` creates the volumes `dvelop_public_documents_data` (SQLite log) and `dvelop_public_documents_secrets`
(generated Django secret key, created on first start with mode 0600). `./branding` is mounted read-only.

By default the port is published on `127.0.0.1:8000` (reachable only from the host itself, for a reverse proxy on the
same host). Both values are set in `.env` (`BIND_ADDRESS`, `HTTP_PORT`). For a quick test from other machines without a
proxy use e.g. `HTTP_PORT=8888`, `BIND_ADDRESS=0.0.0.0`, `TRUSTED_PROXY_COUNT=0` and put the host name you browse to
in `ALLOWED_HOSTS` (plain HTTP – not for production; the status page then needs `STATUS_ALLOW_HTTP=true`). To join the Docker network of your reverse proxy
instead (no port published on the host), use `docker-compose.override.yml.example`; see section 4.

Test:

```bash
curl -I "http://127.0.0.1:8000/public/download?Q4=P000012345" -H "Host: <ALLOWED_HOSTS entry>"
```

## 4. Reverse proxy requirements

- Forward `Host` unchanged and set **`X-Forwarded-For`** and **`X-Forwarded-Proto`** (Nginx:
  `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;` and `proxy_set_header X-Forwarded-Proto $scheme;`;
  Nginx Proxy Manager does both). `TRUSTED_PROXY_COUNT` must equal the number of proxies that set them (1 for one proxy).
  The status page is only served when `X-Forwarded-Proto` says `https`.
- The container port must not be reachable around the proxy (default: published on `127.0.0.1` only). Otherwise
  clients could forge `X-Forwarded-For` and bypass the per-IP rate limits.
- Keep response **buffering on** (nginx default) and set a send timeout (`send_timeout 60s;`): slow clients then do not
  occupy the application's threads. The application additionally caps concurrent downloads and the duration of one download.
- Do not cache `/public/download` in the proxy unless you accept that withdrawn documents stay visible.
- Terminate TLS and (optionally) add HSTS at the proxy.

### Recommended setup: django-auth-stack (optional)

Any reverse proxy that meets the requirements above works. A ready-made option is
[django-auth-stack](https://github.com/scinnod/django-auth-stack) (same author; nginx with TLS handling and
per-service virtual hosts, plus Keycloak SSO for other applications). It is recommended if you already run it for other
services; if not, note that it also starts Keycloak, OAuth2 Proxy and PostgreSQL, which this service does not use – a
plain nginx or Nginx Proxy Manager is then simpler. The service itself needs no login, so it is registered as
**Pattern A** (public by default). Never use Pattern B for it: that would put every download behind a Keycloak login.

1. **Network and service.** On the Docker host, create the shared network and start this service attached to it
   (no port is published, `BIND_ADDRESS`/`HTTP_PORT` are then unused):

   ```bash
   docker network create dvelop_public_documents_backend
   cp docker-compose.override.yml.example docker-compose.override.yml
   # .env: ALLOWED_HOSTS=d3web.jade-hs.de   DMS_BASE_URL=https://dms.jade-hs.de   TRUSTED_PROXY_COUNT=1
   docker compose up -d --build
   docker compose exec dvelop-public-documents python /app/healthcheck.py; echo "exit code $?"   # 0 = healthy
   ```

2. **Register the service in the `.env` of django-auth-stack** (use the next free number if other services exist; the
   stack passes `SERVICE_1` to `SERVICE_5` to nginx). Either run its `./scripts/configure-env.sh` and answer the prompts,
   or add:

   ```bash
   SERVICE_1_NAME=publicdocs                                  # lowercase; used for its nginx config and log file names
   SERVICE_1_ENABLED=true
   SERVICE_1_PATTERN=A
   SERVICE_1_DOMAIN=d3web.jade-hs.de                          # = ALLOWED_HOSTS of this service
   SERVICE_1_UPSTREAM=dvelop_public_documents:8000            # container name and port
   SERVICE_1_NETWORK=dvelop_public_documents_backend          # = network from step 1
   SERVICE_1_MAX_BODY_SIZE=1M                                 # optional; limits request bodies only, not download size
   ```

3. **Apply it in the stack directory.** `./scripts/generate-compose-override.sh` (run automatically by
   `configure-env.sh`) attaches nginx to the network, then `docker compose up -d` and `docker compose restart nginx`.
   The stack uses one certificate for all hosts, so the certificate in its `certs/` directory (or from Let's Encrypt)
   must cover `d3web.jade-hs.de`; DNS of that name must point to the host running the stack.

4. **Test:** `curl -I "https://d3web.jade-hs.de/public/download?Q4=<id>"`, any other path should redirect to
   `https://dms.jade-hs.de/...`, and `https://d3web.jade-hs.de/public/status/` should ask for the status password.

What this combination looks like (checked against the stack's Pattern A template):

- nginx sets `X-Forwarded-For` (appended) and `X-Forwarded-Proto`, so `TRUSTED_PROXY_COUNT=1` is correct and the HTTPS-only
  status page works. The container is reachable only over the dedicated network (nginx and this service), not from the internet.
- Pattern A switches `proxy_buffering` **off** for `/`: documents are streamed straight to the visitor, so a slow client
  occupies one application thread for the duration of its download. The application's caps on concurrent downloads and
  download duration (and nginx's `send_timeout`) limit the effect; for the expected load this is acceptable. If you want
  buffering, change the `location /` block of the stack's Pattern A template for this service.
- The stack answers `/health`, `/static/`, `/media/`, `/sso-login/` and `/oauth2/` itself or forwards them to this service
  (which redirects them to the DMS). All paths of this service live under `/public/`, so nothing collides.
- The stack has no per-path IP restriction for services. To limit the status page to the university network, set
  `STATUS_ALLOWED_IPS` in this service's `.env` (e.g. `STATUS_ALLOWED_IPS=203.0.113.0/24`); `TRUSTED_PROXY_COUNT=1` must be
  correct for that (if another proxy or firewall sits in front of the stack, use 2). Otherwise rely on `STATUS_PASSWORD`
  (HTTPS only, lock-out).
- It sends `Strict-Transport-Security: max-age=31536000; includeSubDomains; preload` for the service host. That is
  fine for a dedicated host name such as `d3web.jade-hs.de`; do not use it on a name that also serves HTTP-only content.

## 5. Moving from the legacy portal (cut-over)

Target situation: the host name **`d3web.jade-hs.de` belongs entirely to this service**, and
**`dms.jade-hs.de` is the one address of the d.velop web client**. Anyone arriving at `d3web.jade-hs.de` with
anything other than a public download link is redirected to the same path on `dms.jade-hs.de`
(`https://d3web.jade-hs.de/dms/r/…/o2/P000012346` → `https://dms.jade-hs.de/dms/r/…/o2/P000012346`; path and query
are kept). The service has no path-based routing requirement; the reverse proxy for `d3web.jade-hs.de` simply points
to this container with `ALLOWED_HOSTS=d3web.jade-hs.de` and `DMS_BASE_URL=https://dms.jade-hs.de` (the one DMS setting is
used for fetching documents and as redirect target).
The service refuses to start if the redirect host is also in `ALLOWED_HOSTS` (it would redirect to itself).

1. Run the new service under a test host name (`ALLOWED_HOSTS=<test host>`) and compare results for the
   public documents against the legacy URLs (status, content type, file name, bytes).
2. Before the switch, check that nothing else relies on `d3web.jade-hs.de` being the web client: bookmarks and
   links keep working through the redirect, but the browser login session is per host name, so users log in
   again at `dms.jade-hs.de`. Also check the d.velop configuration (base/alternative host names) and any
   integrations (e.g. links generated by other systems, the e-campus embedding) that still use `d3web`.
3. Switch the proxy entry of `d3web.jade-hs.de` to this service. Public links work unchanged, directly (no more
   301 to `dms.jade-hs.de/public/download/`).
4. Old links of the form `https://dms.jade-hs.de/public/download/?Q4=…` (the legacy portal's redirect target, possibly
   bookmarked) are still answered by the legacy tool on `dms.jade-hs.de`. Either route that one path
   (`/public/`) of `dms.jade-hs.de` to this service at the reverse proxy, sending `Host: d3web.jade-hs.de` upstream
   (the service itself must never answer for the DMS host), or accept that those few links stop working with the
   DMS update that removes the SOAP interface.
5. When stable, set `REDIRECT_PERMANENT=true`.
6. For documents that are newly shared, consider `READABLE_DOWNLOAD_URLS=true`: links of the form
   `https://d3web.jade-hs.de/public/download/P000012345` (same view, same protection as `?Q4=`); every other path
   keeps being redirected to the DMS. The form at `/public/link` builds such links and checks availability
   (file name, size) before you publish them – enable it with `LINK_TOOL_ACCESS=internal` plus
   `LINK_ALLOWED_IPS` (recommended) or `LINK_TOOL_ACCESS=public`.

## 6. Status page

`https://<host>/public/status` (with or without trailing slash; HTTP Basic, any user name, password = `STATUS_PASSWORD`, at least 16 characters; disabled while empty; **HTTPS only** – over plain HTTP the page answers 403 without asking for a password; repeated wrong passwords lock the page for 15 minutes). For the best protection additionally set `STATUS_ALLOWED_IPS` (university network/VPN) or restrict the path at the reverse proxy:
downloads today / yesterday, average per day, success rate and error count of the last 24 h, daily chart,
most requested documents, DMS session state, last login error, log size. Only requests that reached the DMS count.
`/public/health` (also with or without trailing slash) is the unauthenticated liveness probe used by Docker (it does not call the DMS).

"Success rate" = delivered / all requests that reached the DMS. A high share of *not available* usually means
broken links or missing permissions of the technical user (check `forbidden` rows in the log);
*DMS errors* point to DMS downtime, a revoked/expired API key or network problems.

## 7. Evaluating the log

```bash
# Quick look inside the running container (the image has no sqlite3 binary, but Django's shell works):
docker compose exec dvelop-public-documents python manage.py shell -c "
from django.db.models import Count
from publicdocs.models import DownloadLog
for r in DownloadLog.objects.filter(outcome='ok').values('document_id').annotate(n=Count('id')).order_by('-n')[:20]:
    print(r['document_id'], r['n'])"
```

Table `publicdocs_downloadlog`: `timestamp` (UTC), `document_id`, `outcome` (`ok`, `not_found`, `forbidden`,
`unsupported_type`, `upstream_error`), `blob`, `upstream_status`, `duration_ms`, `size_bytes`, `referrer`, `ip`.

## 8. Maintenance

| Task | How |
|---|---|
| Update | `git pull && docker compose build --pull && docker compose up -d` (migrations run at start). |
| Logs | `docker compose logs dvelop-public-documents` (JSON-file driver, rotated 5 × 10 MB). Application logs contain document ids and outcomes, never client addresses or credentials. |
| Purge now | `docker compose exec dvelop-public-documents python manage.py purge_logs` (otherwise automatic, hourly, on regular requests). |
| Backup | Only `dvelop_public_documents_data` is of interest (statistics). The secret key is regenerated automatically if lost; nothing depends on it. |
| Rotate API key | Create new key in d.velop, edit `.env`, `docker compose up -d`. |
| Change theme/logo | Colour: edit `PRIMARY_COLOR`, `docker compose up -d`. Logo: just replace `branding/logo.png`, no restart; the next page render links the new version and browsers fetch it (assets are cached for a year per version). |

## 9. Troubleshooting

| Symptom | Likely cause |
|---|---|
| Container exits immediately | Message from `manage.py check` or settings validation: `docker compose logs`. |
| All requests 503, log shows `DMS login failed: HTTP 401` | API key wrong/revoked, or technical user locked. |
| `DMS login failed: ConnectError` | DMS unreachable from the container, or internal CA missing (`DMS_CA_BUNDLE`). |
| Large document arrives incomplete | The transfer ran into `DOWNLOAD_MAX_SECONDS` (log: `cut off`), the client disconnected or the DMS stream failed (log: `incomplete: N of M bytes`). Check `docker compose logs`, raise `DOWNLOAD_MAX_SECONDS` if needed. |
| Known document gives 404 page, log row `forbidden` | Technical user lacks read (or export-original) right on it. |
| Log row `unsupported_type` | Original is not a PDF and no PDF rendition exists; widen `ALLOWED_CONTENT_TYPES` only deliberately. |
| 429 for many users of one site | They share a NAT address → raise `RATE_LIMIT_PER_IP`; or `TRUSTED_PROXY_COUNT` is wrong (all clients look like the proxy). |
| 400 "Ungültige Anfrage" for old links | Id does not match `DOCUMENT_ID_PATTERN`. |
| Status page 404 | `STATUS_PASSWORD` is empty. |
