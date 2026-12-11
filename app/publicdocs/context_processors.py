from django.conf import settings
from django.urls import reverse

from . import theme


def branding(request):
    """Values every page template needs. Asset URLs carry a version, so browsers may cache them for a long time."""
    logo = theme.logo_file()
    return {
        "site_name": settings.SITE_NAME,
        "institution_name": settings.INSTITUTION_NAME,
        "branding_language": settings.BRANDING_LANGUAGE,
        "has_logo": logo is not None,
        "logo_url": f"{reverse('logo')}?v={logo[2]}" if logo else "",
        "theme_url": f"{reverse('theme_css')}?v={theme.theme_css(settings.PRIMARY_COLOR)[1]}",
        "imprint_url": settings.IMPRINT_URL,
        "imprint_label": settings.IMPRINT_LABEL,
        "privacy_url": settings.PRIVACY_URL,
        "privacy_label": settings.PRIVACY_LABEL,
        "contact_email": settings.CONTACT_EMAIL,
        "source_url": settings.SOURCE_URL,
    }
