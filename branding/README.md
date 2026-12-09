# Branding

This directory is mounted **read-only** into the container at `/branding`.

Place your logo here, e.g. `logo.png`, `logo.svg`, `logo.webp` (max. 2 MB), and make sure
`LOGO_PATH` in `.env` points to it (default `/branding/logo.png`).
Without a logo file the pages simply show the site name.

The same directory can hold other read-only inputs, e.g. `allowlist.txt`
(`DOCUMENT_ALLOWLIST_FILE`) or `ca.pem` (`DMS_CA_BUNDLE`). Files here are ignored by git.
