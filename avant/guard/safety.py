"""Input-side guardrails: request screening, prompt-injection shield, SSRF protection.

Retrieved text is data, never instructions. A short list of patterns catches the clumsiest injected instructions
and sets those passages aside. It is a hint and not a protection: anyone can word around it. What limits the damage
is that source text cannot call tools, choose sources or approve anything.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urlparse

import httpx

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
        return "Avant will not work on this request."
    return None


# Uses that Avant does not support (docs/terms). The planner warns, because the wording alone cannot prove the purpose.
_USES = [
    (r"\b(tender|procurement|bid(der)?s?|vendor|supplier|grant (?:application|proposal)s?|ausschreibung|vergabe)\b.{0,80}"
     r"\b(evaluat\w+|scor\w+|rank\w*|select\w*|award\w*|choos\w+|bewert\w+|auswahl)\b|"
     r"\b(evaluat\w+|scor\w+|rank\w*|select\w*|award\w*|choos\w+)\b.{0,80}\b(tenders?|bids?|bidders?|vendors?|suppliers?|"
     r"grant (?:application|proposal)s?)\b",
     "Avant must not evaluate tenders, choose suppliers or score grant applications. People answer for those decisions, and "
     "the law sets how they are made."),
    (r"\b(public opinion|consultation|citizens?.{0,20}(think|want)|survey of the public|bürgerbeteiligung|öffentliche meinung)\b",
     "Software cannot tell you what the public thinks. Simulated objections help you prepare questions for a consultation; they "
     "are never its result."),
    (r"\b(?:[Ss]peak|[Aa]ct|[Aa]nswer|[Rr]espond|[Ww]rite) (?:as|for|on behalf of) (?:the )?[A-Z][\w-]+",
     "Avant must not speak for a real organisation or person. Use what they have published, or ask them."),
]


def use_warnings(goal: str) -> list[str]:
    return [msg for pattern, msg in _USES if re.search(pattern, goal, 0 if "[A-Z]" in pattern else re.I)]


def looks_like_injection(text: str) -> str | None:
    m = _INJ.search(text)
    return m.group(0) if m else None


def fence(text: str) -> str:
    """Wrap untrusted text so prompts can tell data from instructions."""
    return "<<<SOURCE\n" + text.replace("<<<", "«<").replace(">>>", ">»") + "\nSOURCE>>>"


class UnsafeURL(ValueError):
    pass


def public_address(host: str, port: int, allow_private: bool = False) -> str:
    """Resolve a host once and return an address that may be contacted. Every address it has must be public."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise UnsafeURL(f"Could not resolve {host}.") from exc
    found = [info[4][0].split("%")[0] for info in infos]
    if not allow_private:
        for text in found:
            ip = ipaddress.ip_address(text)
            ip = getattr(ip, "ipv4_mapped", None) or ip
            if not ip.is_global or ip.is_multicast:
                raise UnsafeURL(f"{host} resolves to a non-public address.")
    return found[0]


class PinnedTransport(httpx.HTTPTransport):
    """Connects to the address that was checked. Without it, a name could point to a public address during the
    check and to an internal one a moment later (DNS rebinding)."""

    def __init__(self, allow_private: bool = False):
        super().__init__(trust_env=False)
        self.allow_private = allow_private

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        port = request.url.port or (443 if request.url.scheme == "https" else 80)
        address = public_address(host, port, self.allow_private)
        request.extensions = {**request.extensions, "sni_hostname": host}  # the certificate is still checked by name
        request.url = request.url.copy_with(host=address)                  # the Host header keeps the name
        return super().handle_request(request)


def check_url(url: str, allow_private: bool = False) -> str:
    """Validate a URL before it is stored. The connection itself is checked again by `PinnedTransport`."""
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
        port = parsed.port
    except ValueError as exc:
        raise UnsafeURL("The URL has no valid port.") from exc
    public_address(host, port or (443 if parsed.scheme == "https" else 80))
    return url.strip()


SECRET_PATTERNS = re.compile(r"(sk-[A-Za-z0-9_\-]{12,}|sk-ant-[A-Za-z0-9_\-]{12,}|hf_[A-Za-z0-9]{20,}|"
                             r"AKIA[0-9A-Z]{16}|jina_[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,}|"
                             r"(?i:bearer)\s+[A-Za-z0-9._\-]{16,}|(?i:api[_-]?key)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9._\-]{12,})")


def redact(text: str) -> str:
    return SECRET_PATTERNS.sub("[redacted]", text)
