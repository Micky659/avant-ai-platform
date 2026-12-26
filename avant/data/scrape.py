"""Fetch user-supplied URLs safely: every hop (including redirects) passes the SSRF check,
responses are size-capped, and only same-site links one level deep are followed."""

from __future__ import annotations

import time
from dataclasses import dataclass
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from ..guard.safety import PinnedTransport, UnsafeURL, check_url
from .ingest import html_to_text, parse_file

UA = "AvantBot/1.0 (fetches single pages that a user names)"
PATIENCE = 20


@dataclass
class Page:
    url: str
    title: str
    text: str


def _get(url: str, allow_private: bool, max_bytes: int) -> httpx.Response:
    ends = time.monotonic() + PATIENCE
    for _ in range(5):
        check_url(url, allow_private)
        with httpx.Client(transport=PinnedTransport(allow_private), headers={"User-Agent": UA}, timeout=12,
                          follow_redirects=False) as client, client.stream("GET", url) as r:
            if r.is_redirect:
                url = urljoin(url, r.headers.get("location", ""))
                continue
            if r.status_code >= 400:
                raise UnsafeURL(f"{url} returned HTTP {r.status_code}.")
            body = bytearray()
            for part in r.iter_bytes():
                body.extend(part)
                if len(body) > max_bytes:
                    raise UnsafeURL(f"{url} is larger than the page limit.")
                if time.monotonic() > ends:     # a server that drips a few bytes a second never trips the timeout above
                    raise UnsafeURL(f"{url} took longer than {PATIENCE} seconds.")
            r._content = bytes(body)  # keep the capped body on the response
            return r
    raise UnsafeURL("Too many redirects.")


def download(url: str, allow_private: bool = False, max_kb: int = 5000) -> tuple[str, bytes]:
    """One file for the checker, kept as it is: (file name with a known ending, bytes)."""
    r = _get(urldefrag(url)[0], allow_private, max_kb * 1024)
    kind = r.headers.get("content-type", "").lower()
    name = urlparse(url).path.rsplit("/", 1)[-1] or urlparse(url).hostname or "page"
    ending = ".pdf" if "pdf" in kind else ".html" if "html" in kind or "xml" in kind else ".txt" if "text/plain" in kind else ""
    if name.lower().endswith((".pdf", ".docx", ".csv", ".md")) and not ending == ".html":
        ending = ""
    elif not ending:
        raise UnsafeURL(f"{url} is neither a web page nor a readable document.")
    return (name if not ending or name.lower().endswith(ending) else name + ending), r.content


def fetch(url: str, max_pages: int = 3, allow_private: bool = False, max_kb: int = 1500) -> list[Page]:
    seed = urldefrag(url)[0]
    pages: list[Page] = []
    queue = [seed]
    seen: set[str] = set()
    host = urlparse(seed).netloc
    while queue and len(pages) < max_pages:
        current = queue.pop(0)
        if current in seen:
            continue
        seen.add(current)
        try:
            r = _get(current, allow_private, max_kb * 1024)
        except (UnsafeURL, httpx.HTTPError) as exc:
            if current == seed:
                raise UnsafeURL(str(exc)) from exc
            continue
        ctype = r.headers.get("content-type", "").lower()
        if "pdf" in ctype:
            text, title = parse_file("page.pdf", r.content), current.rsplit("/", 1)[-1]
        elif "html" in ctype or "xml" in ctype:
            html = r.content.decode(r.encoding or "utf-8", errors="replace")
            title, text = html_to_text(html)
            if current == seed:
                soup = BeautifulSoup(html, "html.parser")
                for a in soup.find_all("a", href=True):
                    link = urldefrag(urljoin(current, a["href"]))[0]
                    p = urlparse(link)
                    if p.netloc == host and p.scheme in ("http", "https") and link not in seen \
                            and not p.path.lower().endswith((".jpg", ".png", ".gif", ".zip", ".mp4", ".css", ".js")):
                        queue.append(link)
        elif "text/plain" in ctype:
            text, title = r.content.decode("utf-8", errors="replace"), current
        else:
            continue
        if len(text) > 200:
            pages.append(Page(current, title or current, text))
    return pages
