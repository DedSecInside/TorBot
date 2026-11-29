import httpx
import pytest

from torbot.modules.linktree import LinkTree, RequestError


def test_page_budget_counts_failures_and_skips_cycles(monkeypatch):
    root = "https://example.test"
    paths = {
        "/": ["/a", "/a#dup", "/missing"],
        "/a": ["/#back", "/missing", "/last", "/over-budget"],
        "/last": [],
    }
    requests = []

    def respond(request):
        path = request.url.path
        requests.append(path)
        if path == "/missing":
            raise httpx.ConnectError("offline")
        links = "".join(f'<a href="{root}{p}">link</a>' for p in paths[path])
        return httpx.Response(200, text="<title>page</title>" + links)

    monkeypatch.setattr(LinkTree, "MAX_PAGES", 4)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        tree = LinkTree(root, 10, client)
        tree.load()
    assert requests == ["/", "/a", "/missing", "/last"]
    assert tree.size() == 3
    assert [p["url"] for p in tree.crawl_failures] == [root + "/missing"]


@pytest.mark.parametrize("mode", ["at_limit", "overflow", "compressed"])
def test_stream_budget_stops_reading_and_closes_response(monkeypatch, mode):
    class Body(httpx.SyncByteStream):
        closed = False

        def __iter__(self):
            assert mode != "compressed", "compressed body read"
            yield b"1234"
            yield b"5678"
            if mode == "overflow":
                yield b"9"
                pytest.fail("continued reading after the byte limit")

        def close(self):
            self.closed = True

    body = Body()

    def respond(request):
        assert request.headers["Accept-Encoding"] == "identity"
        headers = {"Content-Encoding": "gzip"} if mode == "compressed" else {}
        return httpx.Response(200, headers=headers, stream=body)

    monkeypatch.setattr(LinkTree, "MAX_RESPONSE_BYTES", 8)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        tree = LinkTree("http://example.test", 0, client)
        if mode == "at_limit":
            tree.load()
            assert tree.get_node(tree.root).data.text == "12345678"
        else:
            with pytest.raises(RequestError, match="byte limit|compressed"):
                tree.load()
            assert tree.size() == 0
    assert body.closed
