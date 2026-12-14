"""Requests to outside sites (FxEmbed, X's video server) go through `get`, so each one is logged at DEBUG with its
answer, size and time: which sites a run asked, and how they answered, is in the log file."""

import logging
import time
import urllib.error
import urllib.request

from . import units

log = logging.getLogger(__name__)


def get(url: str, headers: dict[str, str], site: str, timeout: float = 20) -> bytes:
    """The body of one GET; HTTPError and URLError pass through (the caller decides what they mean)."""
    request = urllib.request.Request(url, headers=headers)
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body, status = response.read(), response.status
    except urllib.error.HTTPError as e:
        log.debug("%s: GET %s answered %d %s in %.0f ms", site, url, e.code, e.reason, _ms(started))
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        log.debug("%s: GET %s failed after %.0f ms: %s", site, url, _ms(started), e)
        raise
    log.debug("%s: GET %s answered %d, %s in %.0f ms", site, url, status, units.size(len(body)), _ms(started))
    return body


def _ms(started: float) -> float:
    return (time.monotonic() - started) * 1000
