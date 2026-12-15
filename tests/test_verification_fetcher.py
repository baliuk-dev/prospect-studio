import httpx
import pytest

from app.services.verification import fetcher as F
from app.services.verification import resolver as R
from tests.verification_fakes import PUBLIC_IP, FakeResolver, FakeWeb, make_fetcher


@pytest.fixture()
def web():
    return FakeWeb()


@pytest.fixture()
def dns():
    return FakeResolver({"kava.ua": [PUBLIC_IP], "www.kava.ua": [PUBLIC_IP]})


def test_ok_page_is_fetched_through_the_pinned_ip(web, dns):
    web.page("kava.ua", "/", html="<title>Кава</title>")
    with make_fetcher(web, dns) as fetcher:
        result = fetcher.fetch("https://kava.ua")
    assert result.ok and result.status == 200
    assert result.final_url == "https://kava.ua/"
    assert b"Kava" not in result.body and "Кава".encode() in result.body
    assert result.content_type == "text/html" and result.charset == "utf-8"
    request = web.requests[0]
    assert request.url.host == PUBLIC_IP           # connection goes to the checked IP
    assert request.headers["host"] == "kava.ua"    # virtual host preserved
    assert request.extensions.get("sni_hostname") == "kava.ua"
    assert result.ip == PUBLIC_IP


def test_redirect_chain_is_recorded(web, dns):
    web.redirect("kava.ua", "/", "https://www.kava.ua/uk")
    web.page("www.kava.ua", "/uk", html="ok")
    with make_fetcher(web, dns) as fetcher:
        result = fetcher.fetch("http://kava.ua/")
    assert result.ok
    assert result.final_url == "https://www.kava.ua/uk"
    assert result.redirect_chain == [
        {"url": "http://kava.ua/", "status": 301},
        {"url": "https://www.kava.ua/uk", "status": 200},
    ]


def test_relative_redirect(web, dns):
    web.redirect("kava.ua", "/", "/home", status=302)
    web.page("kava.ua", "/home", html="ok")
    with make_fetcher(web, dns) as fetcher:
        assert fetcher.fetch("https://kava.ua/").final_url == "https://kava.ua/home"


def test_redirect_to_private_address_is_blocked(web, dns):
    dns.add("evil.ua", ["10.0.0.5"])
    web.redirect("kava.ua", "/", "http://evil.ua/admin")
    with make_fetcher(web, dns) as fetcher:
        result = fetcher.fetch("https://kava.ua/")
    assert result.error_kind == F.BLOCKED
    assert web.hosts_requested() == ["kava.ua"]  # the private host was never contacted


@pytest.mark.parametrize("location", [
    "http://127.0.0.1/", "http://localhost:8080/", "http://169.254.169.254/latest",
    "file:///etc/passwd", "http://[::1]/",
])
def test_redirect_to_local_targets_is_blocked(web, dns, location):
    web.redirect("kava.ua", "/", location)
    with make_fetcher(web, dns) as fetcher:
        result = fetcher.fetch("https://kava.ua/")
    assert result.error_kind in (F.BLOCKED, F.INVALID_URL)
    assert len(web.requests) == 1


def test_dns_rebinding_to_private_ip_is_blocked(web):
    dns = FakeResolver({"kava.ua": ["93.184.216.34", "192.168.0.1"]})
    with make_fetcher(web, dns) as fetcher:
        result = fetcher.fetch("https://kava.ua/")
    assert result.error_kind == F.BLOCKED
    assert web.requests == []


def test_too_many_redirects(web, dns):
    for i in range(6):
        web.redirect("kava.ua", f"/{i}", f"/{i + 1}")
    with make_fetcher(web, dns, max_redirects=3) as fetcher:
        result = fetcher.fetch("https://kava.ua/0")
    assert result.error_kind == F.TOO_MANY_REDIRECTS
    assert len(web.requests) == 4


def test_redirect_loop(web, dns):
    web.redirect("kava.ua", "/a", "/b")
    web.redirect("kava.ua", "/b", "/a")
    with make_fetcher(web, dns, max_redirects=10) as fetcher:
        result = fetcher.fetch("https://kava.ua/a")
    assert result.error_kind == F.TOO_MANY_REDIRECTS
    assert len(web.requests) == 2


def test_response_size_limit(web, dns):
    web.page("kava.ua", "/", content=b"x" * 200_000)
    with make_fetcher(web, dns, max_bytes=10_000) as fetcher:
        result = fetcher.fetch("https://kava.ua/")
    assert result.ok and result.truncated
    assert len(result.body) == 10_000


def test_non_accepted_body_is_not_read(web, dns):
    web.page("kava.ua", "/", content=b"%PDF" * 1000, content_type="application/pdf")
    with make_fetcher(web, dns) as fetcher:
        result = fetcher.fetch("https://kava.ua/", accept=lambda ctype: ctype == "text/html")
    assert result.ok and result.body == b""
    assert result.content_type == "application/pdf"


def test_error_status_body_is_not_read(web, dns):
    web.page("kava.ua", "/", status=500, html="boom")
    with make_fetcher(web, dns) as fetcher:
        result = fetcher.fetch("https://kava.ua/")
    assert result.status == 500 and not result.ok and result.responded
    assert result.body == b""


def test_dns_errors(web):
    dns = FakeResolver({"slow.ua": R.TEMPORARY})
    with make_fetcher(web, dns) as fetcher:
        assert fetcher.fetch("https://missing.ua/").error_kind == R.NOT_FOUND
        assert fetcher.fetch("https://slow.ua/").error_kind == R.TEMPORARY
    assert web.requests == []


@pytest.mark.parametrize("exc, kind", [
    (httpx.ConnectTimeout("timed out"), F.TIMEOUT),
    (httpx.ReadTimeout("timed out"), F.TIMEOUT),
    (httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"), F.TLS),
    (httpx.ConnectError("Connection refused"), F.CONNECT),
    (httpx.RemoteProtocolError("bad"), F.PROTOCOL),
])
def test_network_errors_are_returned_not_raised(web, dns, exc, kind):
    def fail(request):
        raise exc

    web.route("kava.ua", "/", fail)
    with make_fetcher(web, dns) as fetcher:
        result = fetcher.fetch("https://kava.ua/")
    assert result.error_kind == kind and result.error


def test_blocked_inputs_make_no_requests(web, dns):
    with make_fetcher(web, dns) as fetcher:
        assert fetcher.fetch("http://127.0.0.1/").error_kind == F.BLOCKED
        assert fetcher.fetch("https://kava.ua:22/").error_kind == F.BLOCKED
        assert fetcher.fetch("ftp://kava.ua/").error_kind == F.INVALID_URL
    assert web.requests == [] and dns.calls == []


def test_pacing_waits_between_requests(web, dns):
    web.page("kava.ua", "/", html="ok")
    sleeps = []
    F._Pacer._last = 0.0
    with make_fetcher(web, dns, min_interval_seconds=30, sleep=sleeps.append) as fetcher:
        fetcher.fetch("https://kava.ua/")
        fetcher.fetch("https://kava.ua/")
    assert sleeps and sleeps[-1] > 25
    F._Pacer._last = 0.0


def test_parse_content_type():
    assert F.parse_content_type('text/html; charset="Windows-1251"') == ("text/html", "windows-1251")
    assert F.parse_content_type("") == (None, None)

