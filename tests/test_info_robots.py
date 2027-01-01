import httpx
import pytest

from torbot.modules import info
from torbot.modules.fetch import MAX_RESPONSE_BYTES
from torbot.modules.info import find_robots_paths, get_robots_txt

ROBOTS = """\
User-agent: *
Disallow: /admin/
disallow: /private  # keep out
Allow: /public
Disallow:
Disallow: /*.php$
Disallow: /admin/
"""

PAGE = "<html><body><p>Disallow: /from-the-page</p></body></html>"


@pytest.fixture(autouse=True)
def clear_robots():
    info.robots.clear()
    yield
    info.robots.clear()


def client_for(routes):
    requested = []

    def handler(request):
        requested.append(str(request.url))
        status, body = routes.get(request.url.path, (404, "not found"))
        return httpx.Response(status, text=body)

    return httpx.Client(transport=httpx.MockTransport(handler)), requested


def test_find_robots_paths():
    assert find_robots_paths(ROBOTS) == ["/admin/", "/private", "/public"]


def test_rules_are_read_from_robots_txt_not_the_page(capsys):
    client, requested = client_for({"/robots.txt": (200, ROBOTS)})
    page = httpx.Response(200, text=PAGE)

    get_robots_txt(client, "http://example.onion/some/page", page)

    assert requested == ["http://example.onion/robots.txt"]
    assert info.robots == {
        "http://example.onion/admin/",
        "http://example.onion/private",
        "http://example.onion/public",
    }
    out = capsys.readouterr().out
    assert "ROBOTS ENTRIES:  3" in out
    assert "from-the-page" not in out


def test_missing_robots_txt_adds_nothing(capsys):
    client, _ = client_for({})
    page = httpx.Response(200, text=PAGE)

    get_robots_txt(client, "http://example.onion/", page)

    assert info.robots == set()
    assert "NO Robots.txt found" in capsys.readouterr().out


def test_bare_cr_line_endings():
    assert find_robots_paths("User-agent: *\rDisallow: /admin/\r") == ["/admin/"]


def test_control_characters_removed():
    assert find_robots_paths("Disallow: /a\x1b[2J\x07") == ["/a[2J"]


def test_redirected_robots_txt_is_reported_and_not_followed(capsys):
    requested = []

    def handler(request):
        requested.append(str(request.url))
        return httpx.Response(301, headers={"location": "http://127.0.0.1:8080/admin"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    get_robots_txt(client, "http://example.com/", None)

    assert requested == ["http://example.com/robots.txt"]
    assert info.robots == set()
    out = capsys.readouterr().out
    assert "redirects to http://127.0.0.1:8080/admin; not followed" in out
    assert "NO Robots.txt found" not in out


def test_oversized_robots_txt_is_reported_and_stops_at_the_limit(capsys):
    class Endless(httpx.SyncByteStream):
        def __init__(self):
            self.sent = 0

        def __iter__(self):
            while True:
                if self.sent > MAX_RESPONSE_BYTES:
                    pytest.fail("continued reading after the byte limit")
                self.sent += 65536
                yield b"a" * 65536

    body = Endless()
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, stream=body)
    ))
    get_robots_txt(client, "http://example.com/", None)

    assert info.robots == set()
    out = capsys.readouterr().out
    assert "Robots.txt not read: response exceeds crawl byte limit" in out
    assert "NO Robots.txt found" not in out


def test_compressed_robots_txt_is_reported(capsys):
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, headers={"Content-Encoding": "gzip"}, content=b"x")
    ))
    get_robots_txt(client, "http://example.com/", None)

    assert info.robots == set()
    assert "Robots.txt not read: unsupported compressed response" in capsys.readouterr().out


@pytest.mark.parametrize("status, location, printed", [
    (300, b"/x\x1b[2J\x9b\x07end", "/x[2Jend"),
    (304, b"/x\x1b[2J\x9b\x07end", "/x[2Jend"),
    (399, b"/x\x1b[2J\x9b\x07end", "/x[2Jend"),
    # httpx already refuses ESC in a real redirect status, but not the 8-bit control character
    (301, b"/x\x9bend", "/xend"),
])
def test_redirect_target_is_printed_without_control_characters(capsys, status, location, printed):
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(status, headers=[(b"location", location)])
    ))
    get_robots_txt(client, "http://example.com/", None)

    out = capsys.readouterr().out
    assert not any(ch in out for ch in "\x1b\x9b\x07")
    assert f"redirects to {printed}; not followed" in out
