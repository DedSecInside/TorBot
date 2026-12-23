import json
from unittest.mock import patch

import httpx
import pytest

from torbot.modules.info import execute_all, fetch_html
from torbot.modules.linktree import LinkTree
from torbot.modules.parsing import parse_html

PAGE = (
    "<html><head><title>a&#xD800;b</title></head>"
    "<body>x&#55296;y &#xDFFF; <a href='http://child.test/'>next&#xDBFF;</a></body></html>"
)


def serve(body: bytes, charset: str = "utf-8") -> httpx.Client:
    headers = {"Content-Type": f"text/html; charset={charset}"}
    return httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=body, headers=headers)
    ))


def test_parse_html_replaces_surrogates():
    soup = parse_html(PAGE)
    str(soup).encode("utf-8")
    assert soup.title.text == "a\ufffdb"


@pytest.mark.parametrize("body, charset", [
    (PAGE.encode(), "utf-8"),
    # UTF-7 decodes "+2AA-" straight to a lone surrogate.
    (b"<title>a+2AA-b</title><a href='http://child.test/'>next+2AA-</a>", "utf-7"),
])
def test_crawl_and_exports_survive_surrogates(tmp_path, body, charset):
    with serve(body, charset) as client, patch(
        "torbot.modules.linktree.project_root_directory", str(tmp_path)
    ), patch("torbot.modules.linktree.classify", return_value=["test", 1.0]):
        tree = LinkTree("http://example.test", 1, client)
        tree.load()
        tree.save()
        tree.saveJSON()
        fetch_html(client, "http://example.test", tree, save_html=True)
        result = tree.to_crawl_result(uses_tor=False, include_text=True)

    assert len(tree.all_nodes()) == 2
    assert tree.get_node(tree.root).tag == "a\ufffdb"
    json.dumps(result, ensure_ascii=False).encode("utf-8")


def test_info_survives_surrogates(capsys):
    with serve(f"<meta content='c'>{PAGE}".encode()) as client:
        execute_all(client, "http://example.test")
    capsys.readouterr().out.encode("utf-8")
