"""Requests to outside sites (FxEmbed, X's video server) go through `get`, so each one is logged at DEBUG with its
answer, size and time: which sites a run asked, and how they answered, is in the log file."""

import http.client
import logging
import time
import urllib.error
import urllib.request
from typing import TYPE_CHECKING

from kept.core import units

if TYPE_CHECKING:  # the settings module is the caller's
    from kept.core.settings import ProxySettings

log = logging.getLogger("kept.web")
_opener: urllib.request.OpenerDirector | None = None
_configured = False


def configure(rules: "ProxySettings") -> None:
    """Use the proxy settings (proxy.py, D058) for every later request; `system` keeps urllib's own lookup."""
    global _opener, _configured
    from kept.core import proxy

    _opener = None if rules.web == "system" else urllib.request.build_opener(proxy.web_handler(rules))
    _configured = True


def _open(request: urllib.request.Request, timeout: float) -> http.client.HTTPResponse:
    if not _configured:
        from kept.core import settings

        try:
            configure(settings.load().proxy)
        except (ValueError, OSError) as e:
            log.warning("web proxy settings unusable, using Windows' / the environment's: %s", e)
            configure(settings.ProxySettings())
    return _opener.open(request, timeout=timeout) if _opener else urllib.request.urlopen(request, timeout=timeout)


def get(url: str, headers: dict[str, str], site: str, timeout: float = 20) -> bytes:
    """The body of one GET; HTTPError and URLError pass through (the caller decides what they mean)."""
    request = urllib.request.Request(url, headers=headers)
    started = time.monotonic()
    try:
        with _open(request, timeout) as response:
            body, status = response.read(), response.status
    except urllib.error.HTTPError as e:
        log.debug("%s: GET %s answered %d %s in %.0f ms", site, url, e.code, e.reason, _ms(started))
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        log.debug("%s: GET %s failed after %.0f ms: %s", site, url, _ms(started), e)
        raise
    log.debug("%s: GET %s answered %d, %s in %.0f ms", site, url, status, units.size(len(body)), _ms(started))
    return body


def stream(url: str, headers: dict[str, str], timeout: float = 60) -> http.client.HTTPResponse:
    """An open response to read in pieces (a large download), through the same proxy settings as `get`."""
    log.debug("GET %s (streamed)", url)
    return _open(urllib.request.Request(url, headers=headers), timeout)


def _ms(started: float) -> float:
    return (time.monotonic() - started) * 1000
