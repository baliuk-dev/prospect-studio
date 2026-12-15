"""DNS resolution with a timeout. Replaceable in tests (no real DNS in tests)."""
import socket
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from typing import Protocol

NOT_FOUND = "DNS_NOT_FOUND"
TEMPORARY = "DNS_TEMPORARY"
TIMEOUT = "DNS_TIMEOUT"

# getaddrinfo error codes that mean "this name does not exist" (POSIX and Windows).
_NOT_FOUND_CODES = {
    code for code in (
        getattr(socket, "EAI_NONAME", None),
        getattr(socket, "EAI_NODATA", None),
        11001,  # WSAHOST_NOT_FOUND
        11004,  # WSANO_DATA
    ) if code is not None
}


class DnsError(Exception):
    def __init__(self, message: str, kind: str) -> None:
        super().__init__(message)
        self.kind = kind


class Resolver(Protocol):
    def resolve(self, host: str) -> list[str]:
        """Return IP addresses of host or raise DnsError."""


class SystemResolver:
    """socket.getaddrinfo in a worker thread, so a hanging resolver cannot block a job."""

    _executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="dns")

    def __init__(self, timeout_seconds: float = 5.0) -> None:
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def _lookup(host: str) -> list[str]:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        return list(dict.fromkeys(info[4][0] for info in infos))

    def resolve(self, host: str) -> list[str]:
        future = self._executor.submit(self._lookup, host)
        try:
            return future.result(timeout=self.timeout_seconds)
        except FutureTimeout as exc:
            raise DnsError(f"DNS: тайм-аут для {host}", TIMEOUT) from exc
        except socket.gaierror as exc:
            if exc.errno in _NOT_FOUND_CODES:
                raise DnsError(f"DNS: домен {host} не існує", NOT_FOUND) from exc
            raise DnsError(f"DNS: тимчасова помилка для {host}", TEMPORARY) from exc
        except (OSError, UnicodeError) as exc:
            raise DnsError(f"DNS: помилка для {host}", TEMPORARY) from exc

