import os

from django.conf import settings
from django.urls import reverse


def branding(request):
    """Values every page template needs."""
    return {
        "site_name": settings.SITE_NAME,
        "institution_name": settings.INSTITUTION_NAME,
        "has_logo": os.path.isfile(settings.LOGO_PATH),
        "logo_url": reverse("logo"),
        "theme_url": reverse("theme_css"),
        "imprint_url": settings.IMPRINT_URL,
        "imprint_label": settings.IMPRINT_LABEL,
        "privacy_url": settings.PRIVACY_URL,
        "privacy_label": settings.PRIVACY_LABEL,
        "contact_email": settings.CONTACT_EMAIL,
        "source_url": settings.SOURCE_URL,
    }
