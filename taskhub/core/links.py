"""Important links: saved web addresses of work documents."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit

LINK_CATEGORIES = ("Contractor Services", "Profiling", "RT Engagement", "Data Analytics")

# SharePoint adds these to copied links. They differ each time the same document is copied.
_SHAREPOINT_EXTRAS = {"csf", "e", "web"}


class InvalidLinkError(Exception):
    """The text is not a usable web address. The message is user-friendly."""


@dataclass(frozen=True)
class SavedLink:
    title: str
    url: str
    category: str
    notes: str | None = None
    created_at: datetime | None = None  # timezone-aware UTC, filled in when stored
    updated_at: datetime | None = None
    id: int | None = None  # None until stored

    @property
    def site(self) -> str:
        return urlsplit(self.url).hostname or ""

    def matches(self, text: str) -> bool:
        """Every search word must appear in the title or notes, in any order."""
        searchable = f"{self.title}\n{self.notes or ''}".casefold()
        return all(word in searchable for word in text.casefold().split())


def normalize_link(text: str) -> str:
    """Return a complete web address, or raise InvalidLinkError.

    Only web pages are accepted, because opening another kind of address could
    start a program instead of the browser.
    """
    # Copied text can contain line breaks and invisible characters.
    url = "".join(character for character in text if character.isprintable()).strip()
    if not url:
        raise InvalidLinkError("Enter the web address of the document.")
    if re.search(r"\shttps?://", url, re.IGNORECASE):
        raise InvalidLinkError("Enter only the web address, without other text.")

    has_scheme = re.match(r"https?://", url, re.IGNORECASE)
    if not has_scheme:
        # "name:" starts another kind of address, unless it is a port, as in "site.com:8080".
        if re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", url, re.IGNORECASE) or url.startswith("\\"):
            raise InvalidLinkError(
                "Only web addresses can be saved. They start with https:// or http://"
            )
        url = f"https://{url}"

    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        parts.port  # noqa: B018 (raises ValueError if it is not a valid number)
    except ValueError:
        host = ""
    if host and parts.username is not None:
        raise InvalidLinkError("The address must not contain a user name, password or email.")
    is_ipv6 = ":" in host
    valid_host = is_ipv6 or re.fullmatch(r"[\w-]+(\.[\w-]+)*\.?", host)
    # An internal site can have a name without dots, but then it needs its http://
    if not valid_host or not (has_scheme or "." in host):
        raise InvalidLinkError(
            "This is not a complete web address. Copy it from the browser's address bar."
        )
    return url.replace(" ", "%20")


def find_duplicate(link: SavedLink, links: Iterable[SavedLink]) -> SavedLink | None:
    """Return another saved link that leads to the same page."""
    page = _page(link.url)
    return next((o for o in links if o.id != link.id and _page(o.url) == page), None)


def _page(url: str) -> tuple:
    """Reduce an address to what identifies its page."""
    parts = urlsplit(url)
    host = (parts.hostname or "").removeprefix("www.")
    query = parse_qsl(parts.query, keep_blank_values=True)
    path = parts.path.rstrip("/")
    if host.endswith(".sharepoint.com"):
        path = path.casefold()
        query = [(name, value) for name, value in query if name not in _SHAREPOINT_EXTRAS]
    return host, parts.port, path, sorted(query), parts.fragment
