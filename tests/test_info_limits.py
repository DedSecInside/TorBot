import httpx
import pytest

from torbot.modules import info
from torbot.modules.fetch import MAX_RESPONSE_BYTES, RequestError, fetch_response
from torbot.modules.info import execute_all, fetch_html
from torbot.modules.linktree import LinkTree

SITE = "http://example.test"


class Endless(httpx.SyncByteStream):
    """A body that never ends, and fails the test when read past the limit."""

    def __init__(self):
        self.sent = 0
        self.closed = False

    def __iter__(self):
        while True:
            if self.sent > MAX_RESPONSE_BYTES:
                pytest.fail("continued reading after the byte limit")
            self.sent += 65536
            yield b"a" * 65536

    def close(self):
        self.closed = True


def test_status_checks_do_not_read_the_body(capsys):
    bodies = {}

    def respond(request):
        if request.url.path == "/":
            return httpx.Response(200, text="<title>page</title>")
        if request.url.path == "/robots.txt":
            # robots.txt is read (with the byte limit) because its rules are used.
            return httpx.Response(404)
        body = bodies[request.url.path] = Endless()
        return httpx.Response(200, stream=body)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        execute_all(client, SITE)

    assert len(bodies) == 3
    assert all(body.sent == 0 and body.closed for body in bodies.values())
    out = capsys.readouterr().out
    assert ".git folder exposed publicly" in out
    assert ".SVN folder exposed publicly" in out
    assert ".htaccess file found!" in out
    assert "Error" not in out


@pytest.mark.parametrize("fetch", [
    lambda client: execute_all(client, SITE),
    lambda client: fetch_html(client, SITE, LinkTree(SITE, 0, client)),
])
def test_page_fetch_stops_at_the_byte_limit(fetch):
    body = Endless()
    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=body))
    with httpx.Client(transport=transport) as client:
        with pytest.raises(RequestError, match="byte limit"):
            fetch(client)
    assert body.closed


def test_page_fetch_rejects_compressed_body():
    body = Endless()
    transport = httpx.MockTransport(lambda request: httpx.Response(
        200, headers={"Content-Encoding": "gzip"}, stream=body
    ))
    with httpx.Client(transport=transport) as client:
        with pytest.raises(RequestError, match="compressed"):
            execute_all(client, SITE)
    assert body.sent == 0
    assert body.closed


def test_fetch_response_keeps_status_headers_and_body():
    transport = httpx.MockTransport(lambda request: httpx.Response(
        404, headers={"Content-Type": "text/html; charset=latin-1"}, content=b"caf\xe9"
    ))
    with httpx.Client(transport=transport) as client:
        response = fetch_response(client, SITE)
    assert response.status_code == 404
    assert response.encoding == "latin-1"
    assert info.decode_body(response, response.content) == "caf\u00e9"
