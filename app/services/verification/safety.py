"""SSRF protection for every outgoing request to an address taken from data.

Rules:
- only http/https, no user:password in the URL, only allowed ports;
- no single-label or local-only host names (localhost, *.local, *.internal ...);
- every resolved IP address must be globally routable: private, loopback,
  link-local, multicast, reserved, CGNAT and unspecified addresses are refused
  (IPv4-mapped IPv6 addresses are checked as IPv4).
The fetcher re-checks these rules on every redirect hop and connects to the
already checked IP address (DNS pinning), so a second DNS answer cannot redirect
the connection to an internal address.
"""
import ipaddress
from dataclasses import dataclass
from typing import Iterable, Optional
from urllib.parse import urlsplit, urlunsplit

LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home", ".home.arpa",
                  ".intranet", ".corp", ".localdomain")
LOCAL_NAMES = frozenset({"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"})
DEFAULT_PORTS = {"http": 80, "https": 443}


class UnsafeUrlError(ValueError):
    """The URL must not be requested. kind: INVALID_URL or BLOCKED."""

    def __init__(self, message: str, kind: str = "BLOCKED") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class SafeUrl:
    url: str            # normalised URL (IDNA host, no fragment)
    scheme: str
    host: str           # ASCII (punycode) host, lower case, no brackets
    port: int
    path: str           # path + query, at least "/"
    ip_literal: bool

    @property
    def host_header(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        if self.port == DEFAULT_PORTS[self.scheme]:
            return host
        return f"{host}:{self.port}"

    @property
    def origin(self) -> str:
        return f"{self.scheme}://{self.host_header}"


def _ip(value: str) -> Optional[ipaddress._BaseAddress]:
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def is_public_ip(value: str) -> bool:
    address = _ip(value.split("%", 1)[0])
    if address is None:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        mapped = address.ipv4_mapped or address.sixtofour
        if mapped is not None:
            address = mapped
        elif address.teredo:
            return False
    return bool(
        address.is_global
        and not address.is_multicast
        and not address.is_reserved
        and not address.is_loopback
        and not address.is_link_local
        and not address.is_private
        and not address.is_unspecified
    )


def check_ips(ips: Iterable[str]) -> list[str]:
    """All resolved addresses must be public; otherwise the host is refused."""
    result = list(dict.fromkeys(ips))
    if not result:
        raise UnsafeUrlError("Домен не має IP-адрес", kind="BLOCKED")
    for ip in result:
        if not is_public_ip(ip):
            raise UnsafeUrlError(f"Адреса {ip} не є публічною (захист від SSRF)")
    return result


def _idna(host: str) -> str:
    host = host.strip().rstrip(".").lower()
    if not host:
        raise UnsafeUrlError("Немає домену", kind="INVALID_URL")
    try:
        return host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise UnsafeUrlError("Некоректний домен", kind="INVALID_URL") from exc


def parse_safe_url(url: str, allowed_ports: Iterable[int] = (80, 443)) -> SafeUrl:
    """Validate the URL syntactically. DNS checks happen in the fetcher."""
    text = (url or "").strip()
    if not text or any(ch.isspace() or ord(ch) < 32 for ch in text):
        raise UnsafeUrlError("Некоректна адреса", kind="INVALID_URL")
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError as exc:
        raise UnsafeUrlError("Некоректна адреса", kind="INVALID_URL") from exc
    scheme = parts.scheme.lower()
    if scheme not in DEFAULT_PORTS:
        raise UnsafeUrlError("Дозволені лише http і https", kind="INVALID_URL")
    if parts.username is not None or parts.password is not None:
        raise UnsafeUrlError("Адреса з логіном або паролем не дозволена")
    if not parts.hostname:
        raise UnsafeUrlError("Немає домену", kind="INVALID_URL")

    raw_host = parts.hostname
    literal = _ip(raw_host)
    if literal is not None:
        host = str(literal)
        if not is_public_ip(host):
            raise UnsafeUrlError(f"Адреса {host} не є публічною (захист від SSRF)")
    else:
        host = _idna(raw_host)
        if host in LOCAL_NAMES or host.endswith(LOCAL_SUFFIXES) or "." not in host:
            raise UnsafeUrlError(f"Локальний домен {host} не дозволений")
        if host.replace(".", "").isdigit():
            raise UnsafeUrlError("Некоректна IP-адреса", kind="INVALID_URL")

    port = port or DEFAULT_PORTS[scheme]
    if port not in set(allowed_ports):
        raise UnsafeUrlError(f"Порт {port} не дозволений")

    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    netloc = f"[{host}]" if ":" in host else host
    if port != DEFAULT_PORTS[scheme]:
        netloc = f"{netloc}:{port}"
    normalized = urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))
    return SafeUrl(url=normalized, scheme=scheme, host=host, port=port, path=path,
                   ip_literal=literal is not None)

