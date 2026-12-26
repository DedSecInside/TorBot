import httpx
import pytest

from torbot.modules import info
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
