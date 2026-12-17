from django.conf import settings
from django.urls import path, re_path

from publicdocs import views


def _document_id_fragment() -> str:
    """DOCUMENT_ID_PATTERN as an embeddable fragment for /public/download/<id>; optional ^/$ anchors are removed."""
    pattern = settings.DOCUMENT_ID_PATTERN
    if pattern.startswith("^"):
        pattern = pattern[1:]
    if pattern.endswith("$"):
        pattern = pattern[:-1]
    return pattern


urlpatterns = [
    # Everything this service owns lives under /public/. For the pages people type or link by hand the trailing
    # slash is optional (the legacy portal answered on both variants); both forms serve the same view directly,
    # without a redirect. Not meant for reverse(): these routes are only used by their literal URLs.
    re_path(r"^public/download/?$", views.download, name="download"),
    # Readable variant /public/download/<document id> for future links. Only ids that fully match the configured
    # DOCUMENT_ID_PATTERN reach this route; everything else falls through to the catch-all redirect to the DMS
    # below. The route is always registered; with READABLE_DOWNLOAD_URLS off the view itself redirects like the
    # catch-all, so the default behaviour is unchanged. Same view code as the legacy ?Q4= form.
    re_path(
        rf"^public/download/(?P<document_id>{_document_id_fragment()})/?$",
        views.download_by_id,
        name="download_by_id",
    ),
    re_path(r"^public/link/?$", views.link_builder, name="link_builder"),
    re_path(r"^public/status/?$", views.status, name="status"),
    re_path(r"^public/health/?$", views.health, name="health"),
    path("public/logo", views.logo, name="logo"),
    path("public/theme.css", views.theme_css, name="theme_css"),
    # Anything else goes to the DMS.
    re_path(r"^(?P<path>.*)$", views.redirect_other, name="redirect_other"),
]

handler400 = "publicdocs.views.bad_request"
handler403 = "publicdocs.views.bad_request"
handler404 = "publicdocs.views.not_found"
handler500 = "publicdocs.views.server_error"
