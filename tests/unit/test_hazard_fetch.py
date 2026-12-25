"""The only function that could reach the network, tested without one."""

import http.client
import io
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
import urllib.response

import pytest

from eestifloodrisk import hazard
from eestifloodrisk.errors import InputError
from eestifloodrisk.hazard import ENDPOINT, Reply, SourceError, fetch_https

URL = f"{ENDPOINT}?SERVICE=WFS&BBOX=6499900,499900"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*_, **__):
        raise AssertionError("a test tried to use the network")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


class Response(io.BytesIO):
    status = 200

    def __init__(self, body=b"", content_type="text/xml"):
        super().__init__(body)
        self.headers = {"Content-Type": content_type}
        self.taken = 0

    def read(self, size=-1):
        chunk = super().read(size)
        self.taken += len(chunk)
        return chunk


class Opener:
    """Stands in for the opener and remembers how it was built and used."""

    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def build(self, *handlers):
        self.handlers = handlers
        return self

    def open(self, request, timeout=None):
        self.calls.append((request, timeout))
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


@pytest.fixture
def approved(monkeypatch):
    monkeypatch.setattr(hazard, "LIVE_APPROVED", True)


@pytest.fixture
def play(monkeypatch, approved):
    def install(answer):
        opener = Opener(answer)
        monkeypatch.setattr(urllib.request, "build_opener", opener.build)
        return opener

    return install


def test_live_use_is_switched_off_as_shipped(monkeypatch):
    opener = Opener(Response())
    monkeypatch.setattr(urllib.request, "build_opener", opener.build)
    assert hazard.LIVE_APPROVED is False
    with pytest.raises(InputError, match="switched off") as caught:
        fetch_https(URL, max_bytes=10, timeout=1)
    assert opener.calls == []
    assert "BBOX" not in str(caught.value)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/ows/yleujutusalad?x",
        ENDPOINT,
        f"{ENDPOINT}/other?x",
        "http://teenus.maaamet.ee/ows/yleujutusalad?x",
        "https://teenus.maaamet.ee.example.org/ows/yleujutusalad?x",
        "https://teenus.maaamet.ee" + "@example.org/ows/yleujutusalad?x",
        f" {URL}",
        "",
    ],
)
def test_other_addresses_are_refused(play, url):
    opener = play(Response())
    with pytest.raises(InputError) as caught:
        fetch_https(url, max_bytes=10, timeout=1)
    assert opener.calls == []
    assert not url or url not in str(caught.value)


def test_one_plain_get_request(play):
    opener = play(Response(b"<a/>", "text/xml; charset=UTF-8"))
    reply = fetch_https(URL, max_bytes=10, timeout=7)
    assert reply == Reply(200, "text/xml; charset=UTF-8", b"<a/>")
    ((request, timeout),) = opener.calls
    assert (request.full_url, request.get_method(), request.data) == (URL, "GET", None)
    assert timeout == 7
    assert dict(request.header_items()) == {
        "User-agent": "eestifloodrisk",
        "Accept-encoding": "identity",
    }
    assert opener.answer.closed


def test_certificates_are_checked_and_cookies_are_not_kept(play):
    opener = play(Response())
    fetch_https(URL, max_bytes=10, timeout=1)
    contexts = [h._context for h in opener.handlers if isinstance(h, urllib.request.HTTPSHandler)]
    assert [(c.verify_mode, c.check_hostname) for c in contexts] == [(ssl.CERT_REQUIRED, True)]
    assert not any(isinstance(h, urllib.request.HTTPCookieProcessor) for h in opener.handlers)


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_redirects_are_not_followed(monkeypatch, approved, status):
    asked = []

    class Https(urllib.request.HTTPSHandler):
        """Answers in place of the network; everything around it is the real opener."""

        def https_open(self, request):
            asked.append(request.full_url)
            headers = http.client.parse_headers(
                io.BytesIO(f"Location: {URL}&next\r\n\r\n".encode())
            )
            response = urllib.response.addinfourl(io.BytesIO(b"moved"), headers, URL, status)
            response.msg = "Moved"
            return response

    monkeypatch.setattr(urllib.request, "HTTPSHandler", Https)
    assert fetch_https(URL, max_bytes=10, timeout=5) == Reply(status, "", b"")
    assert asked == [URL]


@pytest.mark.parametrize("status", [400, 403, 429, 500, 503])
def test_error_status_is_returned_without_the_text(play, status):
    play(urllib.error.HTTPError(URL, status, "msg", {}, io.BytesIO(b"secret detail")))
    assert fetch_https(URL, max_bytes=10, timeout=1) == Reply(status, "", b"")


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (TimeoutError("detail"), "timeout"),
        (urllib.error.URLError(TimeoutError("detail")), "timeout"),
        (urllib.error.URLError(ConnectionRefusedError("detail")), "connection_failed"),
        (urllib.error.URLError(ssl.SSLCertVerificationError("detail")), "connection_failed"),
        (ConnectionResetError("detail"), "connection_failed"),
        (http.client.IncompleteRead(b"detail"), "connection_failed"),
        (http.client.BadStatusLine("detail"), "connection_failed"),
    ],
)
def test_failures_become_a_reason_without_detail(play, error, reason):
    play(error)
    with pytest.raises(SourceError) as caught:
        fetch_https(URL, max_bytes=10, timeout=1)
    assert caught.value.reason == str(caught.value) == reason
    assert caught.value.__suppress_context__


def test_size_limit_is_exact_and_stops_the_download(play):
    play(Response(b"x" * 100_000))
    assert len(fetch_https(URL, max_bytes=100_000, timeout=5).body) == 100_000
    response = Response(b"x" * 5_000_000)
    play(response)
    with pytest.raises(SourceError) as caught:
        fetch_https(URL, max_bytes=100_000, timeout=5)
    assert (caught.value.reason, caught.value.received) == ("response_too_large", 100_001)
    assert response.taken == 100_001


class Drip(Response):
    """One byte at a time, each well within the timeout of a socket."""

    def read(self, size=-1):
        time.sleep(0.02)
        self.taken += 1
        return b"x"


def test_slow_drip_ends_at_the_overall_timeout(play):
    play(Drip())
    start = time.monotonic()
    with pytest.raises(SourceError) as caught:
        fetch_https(URL, max_bytes=1_000_000, timeout=0.2)
    assert caught.value.reason == "timeout"
    assert 1 <= caught.value.received <= 10
    assert time.monotonic() - start < 5


def test_an_answer_that_never_comes_ends_at_the_timeout(play):
    release = threading.Event()

    class Silent(Response):
        def read(self, size=-1):
            release.wait(30)
            return b""

    play(Silent())
    try:
        start = time.monotonic()
        with pytest.raises(SourceError, match="timeout"):
            fetch_https(URL, max_bytes=10, timeout=0.1)
        assert time.monotonic() - start < 5
    finally:
        release.set()


def test_a_real_response_is_read_piece_by_piece(play):
    pieces = [b"HTTP/1.1 200 OK\r\nContent-Type: text/xml\r\n\r\n", b"<a", b"/>", b""]

    class Wire(io.RawIOBase):
        def readable(self):
            return True

        def readinto(self, buffer):
            piece = pieces.pop(0)
            buffer[: len(piece)] = piece
            return len(piece)

    class Connection:
        def makefile(self, *_):
            return io.BufferedReader(Wire())

    response = http.client.HTTPResponse(Connection())
    response.begin()
    play(response)
    # A read of more than one piece would need the byte limit to be reached first.
    with pytest.raises(SourceError, match="response_too_large"):
        fetch_https(URL, max_bytes=1, timeout=5)
    assert pieces == [b"/>", b""]


def test_unexpected_errors_are_not_hidden(play):
    play(KeyError("programming error"))
    with pytest.raises(KeyError):
        fetch_https(URL, max_bytes=10, timeout=1)
