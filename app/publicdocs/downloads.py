"""Limits that keep slow or numerous downloads from occupying every worker thread."""

import logging
import threading
import time
from collections import defaultdict

from django.conf import settings

from .netutils import mask_ip

logger = logging.getLogger(__name__)


class DownloadGate:
    """Caps concurrent downloads in total and per client (IPv6 clients are grouped by /64)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._total = 0
        self._per_client = defaultdict(int)

    @staticmethod
    def _key(client_ip: str) -> str:
        return mask_ip(client_ip, 32, 64) or client_ip

    def acquire(self, client_ip: str) -> bool:
        key = self._key(client_ip)
        with self._lock:
            if (
                self._total >= settings.MAX_CONCURRENT_DOWNLOADS
                or self._per_client[key] >= settings.MAX_CONCURRENT_PER_IP
            ):
                return False
            self._total += 1
            self._per_client[key] += 1
            return True

    def release(self, client_ip: str) -> None:
        key = self._key(client_ip)
        with self._lock:
            self._total = max(0, self._total - 1)
            self._per_client[key] -= 1
            if self._per_client[key] <= 0:
                del self._per_client[key]

    def reset(self) -> None:
        with self._lock:
            self._total = 0
            self._per_client.clear()


gate = DownloadGate()


class GuardedStream:
    """
    Wraps a DocumentStream: gives the download slot back exactly once, however the response ends
    (finished, client gone, error, never started), and aborts transfers that take too long.
    """

    def __init__(self, stream, client_ip: str):
        self._stream = stream
        self._client_ip = client_ip
        self._lock = threading.Lock()
        self._released = False

    def __iter__(self):
        deadline = time.monotonic() + settings.DOWNLOAD_MAX_SECONDS
        try:
            for chunk in self._stream:
                yield chunk
                if time.monotonic() > deadline:
                    logger.warning(
                        "download doc=%s aborted: exceeded %d s",
                        self._stream.document_id,
                        settings.DOWNLOAD_MAX_SECONDS,
                    )
                    break
        finally:
            self.close()

    def close(self) -> None:
        self._stream.close()
        with self._lock:
            if self._released:
                return
            self._released = True
        gate.release(self._client_ip)
