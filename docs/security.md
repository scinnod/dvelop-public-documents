# Security notes

## Threat model in one paragraph

The service is reachable by anyone on the internet and uses a privileged technical DMS account on their
behalf. The risks are therefore: (1) exposing documents that were never meant to be public, (2) being abused
to attack or overload the DMS, (3) abuse of the service itself (injection, SSRF, open redirect), (4) leaking
personal data through the statistics log, and (5) supply-chain / container weaknesses.

## Controls

| Risk | Control |
|---|---|
| Exposure of non-public documents | **Primary control is outside the code:** the technical user may only read public documents (d.3 permissions). Sequential ids such as `P000012345` can be enumerated, so assume every readable document is public. Optional second layer: `DOCUMENT_ALLOWLIST_FILE` (fails closed). Only content types in `ALLOWED_CONTENT_TYPES` (default PDF) are delivered. |
| Manipulated URLs / injection | `Q4` must occur exactly once and match `DOCUMENT_ID_PATTERN` with a *full* match (no trailing newline tricks, ≤ 64 chars); only then is it placed into the DMS URL (additionally percent-quoted). The DMS host, repository id and path template are fixed by configuration, so there is no SSRF primitive; redirects from the DMS are never followed. |
| Open redirect | Redirect target = configured base URL + the request path/query; the host can not be influenced. Protocol-relative paths (`//evil`) stay on the DMS host (tested). A start-up check rejects a redirect host that equals one of `ALLOWED_HOSTS` (redirect loop). |
| Overload / abuse | Per-client rate limit (counts every request) and a global limit (counts only valid, not already limited requests, so one client cannot exhaust it with junk); HTTP 429 with `Retry-After`; caps on concurrent downloads (total and per client) and on the duration of one download; DMS timeouts; streaming (no buffering of documents in memory); failed DMS logins are not retried more than once per 5 s; capped container resources. Counters live in memory with a large `MAX_ENTRIES` so that many distinct addresses cannot evict them. |
| Client address spoofing | `X-Forwarded-For` / `X-Forwarded-Proto` are evaluated from the right with the configured number of trusted proxies; entries further left are ignored (tested). `TRUSTED_PROXY_COUNT` defaults to the fail-safe `0`; a start-up warning is shown when it is `>0` while the port is published beyond localhost. **The container port must not be reachable around the proxy.** |
| Content-type confusion / XSS | Only whitelisted types are relayed, `X-Content-Type-Options: nosniff`, file name sanitised and set via Django's `content_disposition_header`. Upstream cookies/headers are not forwarded. Pages are rendered by Django templates (auto-escaping) under a strict CSP (`default-src 'none'; style-src 'self'; img-src 'self'`), `X-Frame-Options: DENY`; Bootstrap is served locally (no third-party requests). An SVG logo is served with a sandboxing CSP. |
| Information disclosure | A document the technical user may not read is shown exactly like a non-existing one (HTTP 404); the reason is only in the log. The status page is disabled unless `STATUS_PASSWORD` (≥ 16 characters, enforced at start-up) is set, is served only over HTTPS (plain HTTP gets 403 *without* an authentication challenge, so browsers never send the password unencrypted), uses constant-time comparison, is rate limited and locks after repeated wrong passwords (10 per client or 30 in total per 15 minutes). Recommended: additionally restrict the path to the university network at the proxy. Error pages never show upstream messages. Host header is validated against `ALLOWED_HOSTS`. |
| Privacy (GDPR) | IP addresses are **off by default**; if enabled they are masked (default /24 resp. /48). The Referer is stored as sent (default `LOG_REFERRER=full`, control characters removed, max. 2048 characters) and may therefore contain query parameters of the referring page; `path`, `origin` or `none` reduce this. No user agent, cookies or sessions. Rows are purged after `LOG_RETENTION_DAYS` and the table is capped at `LOG_MAX_ROWS` (rolling; failed requests are dropped first). Application logs contain no client addresses. Document the log in the university's processing register. |
| Secrets | API key only in `.env` (git-ignored, `chmod 600`) and in the container environment; never logged. Django secret key is generated on first start with mode 0600 in a volume. |
| Container / supply chain | Multi-stage build; dependencies installed with `--require-hashes` from the committed `requirements.txt`; non-root user (uid 10001); read-only root file system; all capabilities dropped; `no-new-privileges`; PID/memory/CPU limits; slim base image (it still contains `/bin/sh`; the entrypoint is a shell script); gunicorn control socket disabled; code owned by root. |
| Unused framework surface | No admin, auth, sessions, CSRF or messages apps – the service only handles `GET` and stores no user state. |

## Known limits

- **Log flooding:** any well-formed id that does not exist creates a `not_found` row (and a DMS request). The rolling
  `LOG_MAX_ROWS` limit bounds the database size; a sustained flood can still push *old failed* rows (and, beyond the limit,
  old delivered rows) out of the statistics. Per-client rate limits make this slow for a single source.
- **Distributed abuse:** a botnet with many addresses can exhaust the global limit (denial of service for the download link)
  – inherent to any public endpoint; mitigate at the proxy/WAF.
- A transfer is logged as delivered when it starts, not when it completes; the logged size is the announced size.

## Residual risks and recommendations

- The service cannot know which documents are "public" – only the technical user's rights can. Review them regularly.
- Rebuild regularly (`docker compose build --pull`) and run `pip-audit -r app/requirements.txt` (see `docs/development.md`) to pick up security fixes; consider pinning the base image by digest in your registry workflow.
- Rate limiting is per process. The design uses a single gunicorn worker with threads; if you ever scale to several workers or containers, move the limiter cache to a shared backend (Redis/memcached).
- A single download is not resumable (no `Range` support) and is not cached by the service.
- Enable HSTS and a WAF/rate limit at the front proxy if the host is exposed to heavy scanning.

## Reporting

Report vulnerabilities to the maintainers privately (not in a public issue tracker).
