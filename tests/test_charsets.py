from unittest.mock import patch

import httpx
import pytest

from torbot.modules.info import execute_all, fetch_html
from torbot.modules.linktree import LinkTree

PAGE = b"<title>t</title><a href='http://child.test/'>next</a>"

# Names Python knows that cannot decode a page with bytes.decode or Response.text.
CHARSETS = [
    "base64", "hex", "rot13", "zlib", "bz2", "quopri", "uu",
    "idna", "undefined", "utf-16", "utf-32",
]


def serve(charset: str) -> httpx.Client:
    headers = {"Content-Type": f"text/html; charset={charset}"}
    return httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=PAGE, headers=headers)
    ))


@pytest.mark.parametrize("charset", CHARSETS)
def test_crawl_survives_unusable_charset(charset):
    with serve(charset) as client, patch(
        "torbot.modules.linktree.classify", return_value=["test", 1.0]
    ):
        tree = LinkTree("http://example.test", 1, client)
        tree.load()

    assert tree.get_node(tree.root) is not None


@pytest.mark.parametrize("charset", CHARSETS)
def test_info_and_html_survive_unusable_charset(charset, capsys):
    with serve(charset) as client:
        execute_all(client, "http://example.test")
        tree = LinkTree("http://example.test", 0, client)
        fetch_html(client, "http://example.test/other", tree)

    assert "HTML file" in capsys.readouterr().out


def test_unusable_charset_falls_back_to_utf8():
    with serve("base64") as client, patch(
        "torbot.modules.linktree.classify", return_value=["test", 1.0]
    ):
        tree = LinkTree("http://example.test", 1, client)
        tree.load()

    assert tree.get_node(tree.root).tag == "t"
    assert len(tree.all_nodes()) == 2
