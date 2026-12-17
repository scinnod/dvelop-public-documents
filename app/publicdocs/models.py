from django.db import models
from django.utils import timezone


class DownloadLog(models.Model):
    """One request that reached the DMS (successful or not). Purged after LOG_RETENTION_DAYS."""

    class Outcome(models.TextChoices):
        OK = "ok", "Delivered"
        NOT_FOUND = "not_found", "Not found"
        FORBIDDEN = "forbidden", "Not permitted for technical user"
        UNSUPPORTED = "unsupported_type", "Unsupported content type"
        UPSTREAM_ERROR = "upstream_error", "DMS unavailable / error"

    class Origin(models.TextChoices):
        DOWNLOAD = "download", "Download"
        CHECK = "check", "Link tool check"

    timestamp = models.DateTimeField(default=timezone.now, db_index=True)
    document_id = models.CharField(max_length=64, db_index=True)
    outcome = models.CharField(max_length=20, choices=Outcome.choices)
    origin = models.CharField(
        max_length=10,
        choices=Origin.choices,
        default=Origin.DOWNLOAD,
        help_text="Where the request came from: the download or the link tool's availability check",
    )
    blob = models.CharField(max_length=8, blank=True, help_text="DMS blob served: main or p1")
    upstream_status = models.PositiveSmallIntegerField(null=True, blank=True)
    duration_ms = models.PositiveIntegerField(default=0, help_text="Time until the DMS answered")
    size_bytes = models.BigIntegerField(null=True, blank=True)
    referrer = models.CharField(max_length=2048, blank=True)
    ip = models.CharField(max_length=45, blank=True, help_text="Masked client address, only if enabled")

    class Meta:
        ordering = ["-timestamp"]
        indexes = [models.Index(fields=["document_id", "timestamp"])]

    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M:%S} {self.document_id} {self.outcome}"
