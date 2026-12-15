"""robots.txt check (RFC 9309) before a page is fetched. Cached per origin for one run."""
from typing import Callable, Optional
from urllib.robotparser import RobotFileParser

from app.services.verification.fetcher import FetchResult, SafeFetcher
from app.services.verification.page import decode_body
from app.services.verification.safety import UnsafeUrlError, parse_safe_url

ROBOTS_MAX_BYTES = 256 * 1024


class RobotsPolicy:
    def __init__(self, fetcher: SafeFetcher, user_agent: str,
                 follow: Optional[Callable[[str], bool]] = None) -> None:
        self.fetcher = fetcher
        self.user_agent = user_agent
        # Optional redirect filter: a refused redirect counts as "no robots.txt" (allow).
        self.follow = follow
        self._cache: dict[str, tuple[Optional[RobotFileParser], bool, FetchResult]] = {}

    def check(self, url: str) -> tuple[bool, Optional[FetchResult]]:
        """(allowed, robots fetch result). Network errors allow: the page fetch reports them."""
        try:
            target = parse_safe_url(url, self.fetcher.allowed_ports)
        except UnsafeUrlError:
            return True, None
        origin = target.origin
        if origin not in self._cache:
            result = self.fetcher.fetch(origin + "/robots.txt", max_bytes=ROBOTS_MAX_BYTES,
                                        accept=lambda ctype: True, follow=self.follow)
            parser: Optional[RobotFileParser] = None
            disallow_all = False
            if result.ok:
                parser = RobotFileParser()
                parser.parse(decode_body(result.body, result.charset).splitlines())
            elif result.status is not None and result.status >= 500:
                disallow_all = True  # RFC 9309: server error = assume complete disallow
            self._cache[origin] = (parser, disallow_all, result)
        parser, disallow_all, result = self._cache[origin]
        if disallow_all:
            return False, result
        if parser is None:
            return True, result
        return parser.can_fetch(self.user_agent, target.url), result

