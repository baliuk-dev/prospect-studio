import socket

import pytest

from app.services.verification import resolver as R
from app.services.verification.safety import UnsafeUrlError, check_ips, is_public_ip, parse_safe_url


@pytest.mark.parametrize("ip", [
    "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1",
    "0.0.0.0", "224.0.0.1", "255.255.255.255", "::1", "fc00::1", "fe80::1",
    "::ffff:127.0.0.1", "::ffff:10.0.0.1", "2001:db8::1", "not-an-ip",
])
def test_private_and_special_ips_are_refused(ip):
    assert is_public_ip(ip) is False


@pytest.mark.parametrize("ip", ["93.184.216.34", "8.8.8.8", "2a00:1450:4001:82a::200e"])
def test_public_ips_are_allowed(ip):
    assert is_public_ip(ip) is True


def test_check_ips_refuses_if_any_address_is_private():
    assert check_ips(["8.8.8.8"]) == ["8.8.8.8"]
    with pytest.raises(UnsafeUrlError):
        check_ips(["8.8.8.8", "127.0.0.1"])
    with pytest.raises(UnsafeUrlError):
        check_ips([])


def test_parse_safe_url_normalises():
    url = parse_safe_url("Kava.UA/menu?x=1#top")
    assert url.url == "https://kava.ua/menu?x=1"
    assert (url.scheme, url.host, url.port, url.path) == ("https", "kava.ua", 443, "/menu?x=1")
    assert url.host_header == "kava.ua"
    idn = parse_safe_url("http://кава.укр")
    assert idn.host.startswith("xn--") and idn.port == 80
    custom = parse_safe_url("http://kava.ua:8080/", allowed_ports=(80, 8080))
    assert custom.host_header == "kava.ua:8080"


@pytest.mark.parametrize("url, kind", [
    ("ftp://kava.ua", "INVALID_URL"),
    ("javascript:alert(1)", "INVALID_URL"),
    ("", "INVALID_URL"),
    ("https://kava .ua", "INVALID_URL"),
    ("https://user:pass@kava.ua", "BLOCKED"),
    ("http://localhost/", "BLOCKED"),
    ("http://router.local/", "BLOCKED"),
    ("http://intranet/", "BLOCKED"),
    ("http://127.0.0.1/", "BLOCKED"),
    ("http://[::1]/", "BLOCKED"),
    ("http://169.254.169.254/latest/meta-data", "BLOCKED"),
    ("https://kava.ua:22/", "BLOCKED"),
    ("http://2130706433/", "BLOCKED"),
])
def test_parse_safe_url_rejects(url, kind):
    with pytest.raises(UnsafeUrlError) as info:
        parse_safe_url(url)
    assert info.value.kind == kind


def test_system_resolver_maps_errors_without_network(monkeypatch):
    resolver = R.SystemResolver(timeout_seconds=1)

    def not_found(*args, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", not_found)
    with pytest.raises(R.DnsError) as info:
        resolver.resolve("nope.example")
    assert info.value.kind == R.NOT_FOUND

    def temporary(*args, **kwargs):
        raise socket.gaierror(socket.EAI_AGAIN, "Temporary failure")

    monkeypatch.setattr(socket, "getaddrinfo", temporary)
    with pytest.raises(R.DnsError) as info:
        resolver.resolve("slow.example")
    assert info.value.kind == R.TEMPORARY

    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
    ])
    assert resolver.resolve("ok.example") == ["93.184.216.34"]


def test_system_resolver_timeout(monkeypatch):
    import threading

    release = threading.Event()

    def hang(*args, **kwargs):
        release.wait(5)
        return []

    monkeypatch.setattr(socket, "getaddrinfo", hang)
    resolver = R.SystemResolver(timeout_seconds=0.1)
    try:
        with pytest.raises(R.DnsError) as info:
            resolver.resolve("hang.example")
        assert info.value.kind == R.TIMEOUT
    finally:
        release.set()

