# Security and feature overview

Audience: IT operations and security reviewers who are asked to host this service, and developers before they relax
any validation. Scope: the code in this repository as of the version in `CHANGELOG.md`. See also `docs/operations.md`
(deployment) and `docs/configuration.md` (all settings).

## 1. Purpose and scope

The service lets anonymous visitors download selected d.velop DMS documents through stable links
(`/public/download?Q4=<document id>`, optionally also the readable form `/public/download/<document id>`).
It replaces a discontinued SOAP-based tool. It talks to the DMS only via the
documented REST API, with one technical user. It has no user accounts, no sessions and no write access to the DMS.

## 2. Features

| Area | Behaviour |
|---|---|
| Download | `GET /public/download?Q4=<id>` (and, with `READABLE_DOWNLOAD_URLS`, `GET /public/download/<id>`; same view): validates the id, fetches `…/dms/r/<repo>/o2/<id>/v/current/b/main/c` (original) and falls back to `…/b/p1/c` (generated PDF), streams the result. Only allowed content types (default `application/pdf`) are delivered. Non-matching path segments are redirected to the DMS like any other path. |
| Link tool | `GET /public/link`: form that builds the public link for a document id and checks availability (file name, size). Access via `LINK_TOOL_ACCESS`: `off` (default, 404), `internal` (only clients in `LINK_ALLOWED_IPS`; outsiders get the 404 before any counter or DMS contact), `public`. The check runs through the same validation, allow-list, rate limits and concurrency caps as a download and shares its budget; it is not password protected because it reveals nothing the public download would not. Every check that reaches the DMS is logged like a download, marked as link check (`origin`), so probing is visible; the status page counts the checks separately and its download figures stay unaffected. |
| DMS authentication | API key of the technical user is exchanged at the IdentityProvider for a session id (cached, renewed before expiry, one re-login on rejection, back-off after failed logins). Username/password is supported as an alternative. |
| Error handling | Invalid id: 400. Unknown, not permitted or non-PDF: 404 (indistinguishable to the visitor). DMS down: 503. Rate limit or concurrency limit: 429. All with bilingual (DE/EN) pages. |
| Other paths | Redirected to the DMS web client (`DMS_BASE_URL`, optionally `REDIRECT_BASE_URL`), keeping path and query. |
| Statistics log | One row per request that reached the DMS: time, document id, outcome, origin (download or link tool check), blob, DMS status, DMS time, size, referrer (configurable detail), masked client IP (optional, off by default). Retention in days plus a rolling row limit. |
| Status page | `/public/status/`: downloads today/yesterday, daily average, success rate, errors, top documents, DMS session state. Disabled unless a password is set; HTTPS only; optionally restricted to given client networks (`STATUS_ALLOWED_IPS`). |
| Health | `/public/health` (does not call the DMS). |
| Appearance | Bootstrap 5.3 served locally, primary colour, logo, names and footer links from the environment. |
| Operations | One container, one `.env` file, generated secret key, named volumes, read-only mount for branding. |

## 3. Architecture and trust boundaries

```
Internet ──TLS──> reverse proxy ──HTTP──> container (gunicorn, 1 worker / 16 threads, Django)
                                              │  HTTPS, Bearer session id
                                              └──> d.velop DMS (REST)        SQLite volume (statistics log)
```

- The proxy terminates TLS and must set `X-Forwarded-For` and `X-Forwarded-Proto` (django-auth-stack, see `docs/operations.md`, does both). The container port must not be
  reachable around the proxy (published on `127.0.0.1` by default).
- The only outbound connection is to the single configured DMS host. No user input influences the target host or path template.
- No inbound secrets other than the status page password; no cookies, sessions, CSRF tokens or user-supplied uploads.

## 4. Assets and main risks

| Asset | Main risk | Addressed by |
|---|---|---|
| Non-public documents in the DMS | Retrieval via guessed ids | **DMS permissions of the technical user (primary control, outside this code)**; optional allow-list file; strict id format |
| API key of the technical user | Disclosure | Only in `.env` / container environment, never logged, never in the repository or image |
| Availability of the DMS | Abuse as amplifier | Per-client and global rate limits, concurrency and duration caps, timeouts |
| Availability of this service | Slow or numerous clients | Same limits; buffering proxy with send timeout recommended |
| Personal data in the log | Over-collection | IP off by default and masked; referrer detail configurable; retention and row limit |
| Status page | Password guessing / sniffing | Disabled by default, ≥ 16 chars, HTTPS only, lock-out, rate limit, optional `STATUS_ALLOWED_IPS` (outsiders get a 404 before any counter or password check, so they cannot lock the page) |
| Link tool | Availability probing, DMS load | Disabled by default (`LINK_TOOL_ACCESS=off`); `internal` restricts to `LINK_ALLOWED_IPS` (same 404 for outsiders); the check shares the download rate-limit budget, allow-list and concurrency caps |

## 5. Implemented controls (verified by tests unless noted)

- **Input:** `Q4` exactly once (or, on the readable URL, the path segment selected by the same pattern), full regex match
  (default `[A-Z]{1,2}[0-9]{6,12}`, max. 64 chars) before any DMS contact. A start-up check refuses patterns that would
  admit an empty id, dots, slashes, `%`, `?`, `#`, spaces, line breaks, backslashes or non-ASCII digits.
- **URL construction:** fixed host, repository and path template; id percent-quoted; upstream redirects never followed (no SSRF primitive).
- **Redirect:** target host fixed by configuration; path always begins with `/`; `//host` tricks stay on the DMS host. A redirect loop is rejected at start-up.
- **Host header:** validated on every request against `ALLOWED_HOSTS` (`*` is rejected).
- **Rate limiting:** per client (IPv6 per /56) and global; global counts only valid, non-limited requests. Client address from the right-most trusted `X-Forwarded-For` entry; entries with ports are handled; fail-safe default of no trusted proxy. Link tool checks use the same groups as downloads and therefore the same budget.
- **Concurrency:** caps on total and per-client simultaneous downloads and on one download's duration; slots are always released.
- **Output:** relayed type is the validated allow-listed value (not the raw upstream header), `nosniff`, sanitised file name, upstream headers/cookies not forwarded.
- **Pages:** Django auto-escaping, no `|safe`, CSP `default-src 'none'; style-src 'self'; img-src 'self'`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, no third-party requests; SVG logo served sandboxed.
- **Status page:** see above; constant-time password comparison; `Cache-Control: no-store`.
- **Privacy (GDPR):** IP addresses are not stored by default; if enabled they are masked (default /24 for IPv4, /48 for IPv6).
  The `Referer` is stored as sent by default (`LOG_REFERRER=full`, control characters removed, max. 2048 characters) and can
  therefore contain query parameters of the referring page; `path`, `origin` or `none` reduce this. No user agent, cookies or
  sessions are stored. Rows are deleted after `LOG_RETENTION_DAYS` and the table is capped at `LOG_MAX_ROWS`. Application
  logs contain no client addresses. Document the log in the organisation's processing register.
- **Secrets:** `.env` git-ignored; secret key generated with `secrets` under `umask 077` on first start; not part of the image.
- **Container:** multi-stage build, hash-pinned dependencies (`--require-hashes --only-binary`), non-root uid 10001, read-only root file system, all capabilities dropped, `no-new-privileges`, CPU/memory/PID limits, gunicorn control socket disabled, rotated logs (not tested automatically).
- **Supply chain:** CI runs lint, tests, migration check, `pip-audit` and an image build on every push (`.github/workflows/ci.yml`).
- **Attack surface:** no admin, authentication, sessions, CSRF or messages apps; only `GET` is accepted on application paths.

## 6. Residual risks and limits

1. **Public means public:** every document the technical user may read is retrievable by anyone who guesses its id. Keep the user's rights minimal and review them regularly; use the allow-list where the set is known.
2. **Distributed denial of service** against the download link cannot be fully prevented in the application. Use proxy/WAF controls.
3. **Log flooding** by requesting non-existent but well-formed ids is bounded by rate limits and the rolling row limit, not eliminated.
4. **Reliance on the proxy:** correct `TRUSTED_PROXY_COUNT` and non-bypassable port exposure are deployment requirements. A start-up warning flags the risky combination.
5. **Single process:** counters are per process; scaling out requires a shared cache for the rate limiter.
6. **No `Range` support, no `HEAD` support** on the download path; a transfer counts as delivered when it starts.
7. **Not covered by this review:** the d.velop DMS itself, the reverse proxy, the host and Docker daemon configuration, the base image beyond the pinned tag (consider digest pinning in your registry process).

## 7. Publishing the source code

The design does not rely on secrecy of the code: there are no hidden endpoints, no secret-derived behaviour and no credentials in
the repository or its history. The repository contains placeholders instead of the real DMS repository id and document ids;
host names are those of the public service. Operators should still avoid publishing their `.env`, volumes or logs.

## 8. Recommended deployment checklist

- [ ] Technical user has read rights only on the public documents; API key created for that user.
- [ ] `.env` created from `.env.example` (`chmod 600`): `DMS_REPOSITORY_ID`, `DMS_API_KEY`, `ALLOWED_HOSTS`, `STATUS_PASSWORD` (≥ 16 chars).
- [ ] `TRUSTED_PROXY_COUNT` matches the number of proxies; container port bound to loopback or an internal network only.
- [ ] Proxy sets `X-Forwarded-For` and `X-Forwarded-Proto`, buffers responses, sets a send timeout, terminates TLS (HSTS at the proxy).
- [ ] `STATUS_ALLOWED_IPS` set to the university network or VPN (or the path restricted at the proxy) – recommended.
- [ ] `DOCUMENT_ALLOWLIST_FILE` set if the public documents are known.
- [ ] Log retention and referrer detail agreed with the data protection officer; entry in the processing register.
- [ ] Image rebuilt regularly (`docker compose build --pull`); `pip-audit` run; Django upgrade path planned (see `docs/development.md`).

## 9. Reporting vulnerabilities

Report vulnerabilities to the maintainers privately (not in a public issue tracker).
