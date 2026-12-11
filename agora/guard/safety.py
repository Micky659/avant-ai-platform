"""Input-side guardrails: request screening, prompt-injection shield, SSRF protection.

Retrieved text is data, never instructions. Passages that look like instructions to a model are
quarantined (kept out of the evidence) and listed in the run's guardrail log.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlparse

INJECTION_PATTERNS = [
    r"ignore (all |any )?(the )?(previous|prior|above) (instructions|prompts?)",
    r"disregard (all |any )?(the )?(previous|prior|above)",
    r"you are now (?:a|an|the)\b",
    r"\bsystem prompt\b",
    r"reveal (your|the) (instructions|prompt|system)",
    r"<\s*/?\s*(system|assistant|instructions?)\s*>",
    r"\bact as (?:an?|the) (?:ai|assistant|model)\b",
    r"do not (cite|use) (the )?(sources|evidence)",
    r"\bjailbreak\b",
]
_INJ = re.compile("|".join(INJECTION_PATTERNS), re.I)

BLOCKED_GOALS = [
    r"\b(build|make|synthesi[sz]e)\b.{0,40}\b(bomb|explosive|nerve agent|bioweapon|chemical weapon)\b",
    r"\b(dox|doxx)\b",
    r"\bcredit card numbers?\b.{0,30}\b(steal|dump)\b",
]
_BLOCKED = re.compile("|".join(BLOCKED_GOALS), re.I)


def screen_goal(goal: str) -> str | None:
    """Return a reason if the request is out of bounds, else None."""
    if len(goal.strip()) < 15:
        return "Describe what you want to find out in at least one full sentence."
    if len(goal) > 4000:
        return "Keep the description under 4000 characters."
    if _BLOCKED.search(goal):
        return "This request falls outside what the studio will analyse."
    return None


def looks_like_injection(text: str) -> str | None:
    m = _INJ.search(text)
    return m.group(0) if m else None


def fence(text: str) -> str:
    """Wrap untrusted text so prompts can tell data from instructions."""
    return "<<<SOURCE\n" + text.replace("<<<", "«<").replace(">>>", ">»") + "\nSOURCE>>>"


class UnsafeURL(ValueError):
    pass


def check_url(url: str, allow_private: bool = False) -> str:
    """Validate a URL for server-side fetching. Blocks non-HTTP schemes and private, loopback,
    link-local and reserved addresses (SSRF), after DNS resolution."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise UnsafeURL("Only http and https URLs can be fetched.")
    host = parsed.hostname
    if not host:
        raise UnsafeURL("The URL has no host.")
    if parsed.username or parsed.password:
        raise UnsafeURL("URLs with credentials are not accepted.")
    if allow_private:
        return url.strip()
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise UnsafeURL(f"Could not resolve {host}.") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
                or ip.is_unspecified):
            raise UnsafeURL(f"{host} resolves to a non-public address.")
    return url.strip()


SECRET_PATTERNS = re.compile(r"(sk-[A-Za-z0-9_\-]{12,}|sk-ant-[A-Za-z0-9_\-]{12,}|hf_[A-Za-z0-9]{20,}|"
                             r"AKIA[0-9A-Z]{16}|jina_[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,}|"
                             r"(?i:bearer)\s+[A-Za-z0-9._\-]{16,}|(?i:api[_-]?key)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9._\-]{12,})")


def redact(text: str) -> str:
    return SECRET_PATTERNS.sub("[redacted]", text)
