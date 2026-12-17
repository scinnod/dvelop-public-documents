"""Writing, purging and evaluating the download log."""

import logging
import threading
import time
from datetime import timedelta

from django.conf import settings
from django.db import DatabaseError
from django.db.models import Count, Max, Min, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from .models import DownloadLog
from .netutils import mask_ip, sanitize_referrer

logger = logging.getLogger(__name__)

PURGE_INTERVAL_SECONDS = 3600
PURGE_EVERY_N_WRITES = 500  # also check early, so a flood cannot outgrow LOG_MAX_ROWS by much
DELETE_CHUNK = 500
_purge_lock = threading.Lock()
_last_purge: float | None = None
_writes_since_purge = 0


def record(
    request,
    *,
    client_ip: str,
    document_id: str,
    outcome: str,
    origin: str = DownloadLog.Origin.DOWNLOAD,
    blob: str = "",
    upstream_status: int | None = None,
    duration_ms: int = 0,
    size: int | None = None,
) -> None:
    """Persist one log row (origin: download or link tool check).

    A failing database must never prevent document delivery."""
    global _writes_since_purge
    try:
        DownloadLog.objects.create(
            document_id=document_id,
            outcome=outcome,
            origin=origin,
            blob=blob,
            upstream_status=upstream_status,
            duration_ms=duration_ms,
            size_bytes=size,
            referrer=sanitize_referrer(request.headers.get("Referer", ""), settings.LOG_REFERRER),
            ip=mask_ip(client_ip, settings.LOG_IPV4_PREFIX, settings.LOG_IPV6_PREFIX)
            if settings.LOG_IP_ENABLED
            else "",
        )
    except DatabaseError:
        logger.exception("Could not write download log for %s", document_id)
        return
    with _purge_lock:
        _writes_since_purge += 1


def _delete_oldest(queryset, count: int) -> int:
    deleted = 0
    while deleted < count:
        ids = list(queryset.order_by("timestamp").values_list("pk", flat=True)[: min(DELETE_CHUNK, count - deleted)])
        if not ids:
            break
        DownloadLog.objects.filter(pk__in=ids).delete()
        deleted += len(ids)
    return deleted


def trim_to_max_rows() -> int:
    """Rolling limit: delete the oldest rows above LOG_MAX_ROWS, failed requests before delivered ones."""
    excess = DownloadLog.objects.count() - settings.LOG_MAX_ROWS
    if excess <= 0:
        return 0
    deleted = _delete_oldest(DownloadLog.objects.exclude(outcome=DownloadLog.Outcome.OK), excess)
    if deleted < excess:
        deleted += _delete_oldest(DownloadLog.objects.all(), excess - deleted)
    logger.warning("Download log exceeded LOG_MAX_ROWS=%d; deleted the %d oldest rows", settings.LOG_MAX_ROWS, deleted)
    return deleted


def purge_old_logs(now=None) -> int:
    """Delete rows older than the retention period, then enforce the row limit."""
    cutoff = (now or timezone.now()) - timedelta(days=settings.LOG_RETENTION_DAYS)
    deleted, _ = DownloadLog.objects.filter(timestamp__lt=cutoff).delete()
    if deleted:
        logger.info("Purged %d download log rows older than %d days", deleted, settings.LOG_RETENTION_DAYS)
    return deleted + trim_to_max_rows()


def maybe_purge() -> None:
    """Purge hourly or after many writes, piggybacking on ordinary requests."""
    global _last_purge, _writes_since_purge
    with _purge_lock:
        due = (
            _last_purge is None
            or time.monotonic() - _last_purge >= PURGE_INTERVAL_SECONDS
            or _writes_since_purge >= PURGE_EVERY_N_WRITES
        )
        if not due:
            return
        _last_purge = time.monotonic()
        _writes_since_purge = 0
    try:
        purge_old_logs()
    except DatabaseError:
        logger.exception("Purging the download log failed")


def reset_purge_timer() -> None:
    global _last_purge, _writes_since_purge
    _last_purge = None
    _writes_since_purge = 0


def compute_statistics(now=None) -> dict:
    """Aggregate figures for the status page. Download figures count downloads only; link tool
    checks are reported separately so that probing stays visible without distorting them."""
    now = now or timezone.now()
    tz = timezone.get_current_timezone()
    today = timezone.localtime(now, tz).date()
    window_days = settings.STATUS_WINDOW_DAYS
    window_start = now - timedelta(days=window_days)
    ok = DownloadLog.Outcome.OK
    downloads = DownloadLog.objects.filter(origin=DownloadLog.Origin.DOWNLOAD)

    last_24h = downloads.filter(timestamp__gte=now - timedelta(hours=24)).aggregate(
        total=Count("id"),
        delivered=Count("id", filter=Q(outcome=ok)),
        unavailable=Count(
            "id",
            filter=Q(
                outcome__in=[
                    DownloadLog.Outcome.NOT_FOUND,
                    DownloadLog.Outcome.FORBIDDEN,
                    DownloadLog.Outcome.UNSUPPORTED,
                ]
            ),
        ),
        errors=Count("id", filter=Q(outcome=DownloadLog.Outcome.UPSTREAM_ERROR)),
    )

    daily_rows = (
        downloads.filter(timestamp__gte=window_start, outcome=ok)
        .annotate(day=TruncDate("timestamp", tzinfo=tz))
        .values("day")
        .annotate(count=Count("id"))
    )
    per_day = {row["day"]: row["count"] for row in daily_rows}

    bounds = DownloadLog.objects.aggregate(first=Min("timestamp"), last=Max("timestamp"), rows=Count("id"))
    # Days actually covered by data inside the window (young installations would otherwise be diluted).
    observed_days = window_days
    if bounds["first"]:
        observed_days = max(1, min(window_days, (today - timezone.localtime(bounds["first"], tz).date()).days + 1))
    delivered_in_window = sum(per_day.values())

    chart_days = min(window_days, 14)
    daily = [
        {"day": today - timedelta(days=offset), "count": per_day.get(today - timedelta(days=offset), 0)}
        for offset in range(chart_days)
    ]
    top_documents = list(
        downloads.filter(timestamp__gte=window_start, outcome=ok)
        .values("document_id")
        .annotate(count=Count("id"))
        .order_by("-count", "document_id")[:10]
    )
    last_ok = downloads.filter(outcome=ok).aggregate(t=Max("timestamp"))["t"]
    last_error = DownloadLog.objects.filter(outcome=DownloadLog.Outcome.UPSTREAM_ERROR).aggregate(t=Max("timestamp"))[
        "t"
    ]
    checks_last_24h = DownloadLog.objects.filter(
        timestamp__gte=now - timedelta(hours=24), origin=DownloadLog.Origin.CHECK
    ).count()
    return {
        "now": now,
        "window_days": window_days,
        "today": per_day.get(today, 0),
        "yesterday": per_day.get(today - timedelta(days=1), 0),
        "average_per_day": round(delivered_in_window / observed_days, 1),
        "delivered_in_window": delivered_in_window,
        "last_24h": last_24h,
        "success_rate_24h": round(100 * last_24h["delivered"] / last_24h["total"], 1) if last_24h["total"] else None,
        "daily": daily,
        "daily_max": max([d["count"] for d in daily] + [1]),
        "top_documents": top_documents,
        "last_ok": last_ok,
        "last_error": last_error,
        "checks_last_24h": checks_last_24h,
        "log_rows": bounds["rows"],
        "oldest_entry": bounds["first"],
        "retention_days": settings.LOG_RETENTION_DAYS,
    }
