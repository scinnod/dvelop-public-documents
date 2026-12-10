from django.urls import path, re_path

from publicdocs import views

urlpatterns = [
    # Everything this service owns lives under /public/. For the pages people type or link by hand the trailing
    # slash is optional (the legacy portal answered on both variants); both forms serve the same view directly,
    # without a redirect. Not meant for reverse(): these routes are only used by their literal URLs.
    re_path(r"^public/download/?$", views.download, name="download"),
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
