"""Addresses, whatever the source (D101 step 4): a link without its share trackers, the configured mirrors of a link
(settings [[links.mirrors]]), and the previewers whose silence means a post is gone. Telegram's own links
(t.me posts, Instant View templates) stay in sources/telegram/links.py."""

import logging
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from kept.core.settings import DEFAULT_MIRRORS, MirrorRule

log = logging.getLogger("kept.links")

# Sites recognised in links, by host (any subdomain: www., m., mobile., music.).
SITES: dict[str, tuple[str, ...]] = {
    "twitter": (
        "x.com",
        "twitter.com",
        "fixupx.com",
        "fxtwitter.com",
        "vxtwitter.com",
        "fixvx.com",
        "twittpr.com",
        "xcancel.com",
        "nitter.net",
    ),
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
}


# Link shorteners whose target Telegram's preview names (its display_url): the target gets the mirrors a link to it
# would (the user: "we can expand short twitter links and pass it through the fixupx"). Asked by Telegram, never
# directly: t.co does not answer this PC (its connection is cut, 2026-12-25).
SHORTENERS = ("t.co",)


def is_short(url: str) -> bool:
    return (urlsplit(url).hostname or "").lower() in SHORTENERS


# Query parameters that only say who shared a link and where from; anywhere.
TRACKERS = re.compile(
    r"^(utm_\w+|fbclid|gclid|yclid|dclid|msclkid|mc_cid|mc_eid|igsh|igshid|si|mibextid|ref_src|"
    r"ref_url|share_id|feature|pp)$",
    re.IGNORECASE,
)
# Hosts whose post links need no query at all: x.com's ?s=…&t=… are share trackers too, and Instagram's share tag
# takes a new name every so often (igsh, then bqrl=…, fqnt=…).
INSTAGRAM_HOSTS = ("instagram.com", "uuinstagram.com", "kkinstagram.com", "vxinstagram.com", "ddinstagram.com")
NO_QUERY_HOSTS = SITES["twitter"] + INSTAGRAM_HOSTS


def clean_url(url: str) -> str:
    """The link without share trackers and without a fragment: what Telegram is asked about."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("mobile.").removeprefix("m.")
    if host in NO_QUERY_HOSTS:
        query = ""
    else:
        query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKERS.match(k)])
    return urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


X_HOSTS = ("x.com", "twitter.com")
X_SHARE = ("s", "t")  # x.com's share trackers: ?t=<who shared it>&s=<from which app>
X_POST = re.compile(r"/(?:[A-Za-z0-9_]{1,30}|i(?:/web)?)/status/\d+", re.IGNORECASE)
RELINK_HOST = "fixupx.com"
_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)


def relinked(url: str) -> str:
    """A link as the relink job writes it into the user's messages (D229, Q244, Q250): kept's share trackers dropped
    (TRACKERS anywhere, x.com's s= and t=, the whole query of an X post's or an Instagram link: their share tags change
    names, ?RO=… and ?EC=… on x.com, 2026-12-27), and an X post's host made fixupx.com (Q244:
    x.com, twitter.com, www. and mobile.). The path, the other parameters and the fragment stay; the link comes back
    exactly as written when nothing changes, and without a scheme when it had none."""
    bare = not _SCHEME.match(url)
    parts = urlsplit("https://" + url if bare else url)
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("mobile.").removeprefix("m.")
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    post = host in X_HOSTS and bool(X_POST.match(parts.path))
    if host in INSTAGRAM_HOSTS or post:  # their share tag takes a new name every so often (x.com: ?RO=…, ?EC=…)
        kept_pairs = []
    else:
        kept_pairs = [
            (k, v) for k, v in pairs if not TRACKERS.match(k) and not (host in X_HOSTS and k.lower() in X_SHARE)
        ]
    query = parts.query if kept_pairs == pairs else urlencode(kept_pairs)
    netloc = RELINK_HOST if post else parts.netloc
    if query == parts.query and netloc == parts.netloc:
        return url
    found = urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))
    return found.removeprefix("https://") if bare else found


def mirrors_of(url: str, rules: tuple[MirrorRule, ...]) -> list[tuple[MirrorRule, str]]:
    """(rule, mirror URL) for every configured mirror whose pattern matches the URL."""
    found = []
    for rule in rules:
        match = re.match(rule.match, url, re.IGNORECASE)
        if match:
            try:
                found.append((rule, rule.mirror.format(**match.groupdict())))
            except (KeyError, IndexError) as e:
                log.warning("mirror rule %s: template needs a group the pattern does not have: %s", rule.name, e)
    return found


def mirror_of(url: str, rules: tuple[MirrorRule, ...] = DEFAULT_MIRRORS) -> str | None:
    """The first mirror URL for this link, else None."""
    found = mirrors_of(url, rules)
    return found[0][1] if found else None


# FxEmbed's hosts build a preview for any post that exists: none there means the post was deleted (or its account
# went private or was suspended). Mirrors are such previewers by definition.
PREVIEWERS = ("fixupx.com", "fxtwitter.com")


def on_previewer(url: str) -> bool:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.") in PREVIEWERS
