"""
Parsing of untrusted page content.
"""
import re

import httpx
from bs4 import BeautifulSoup

# Lone UTF-16 surrogates cannot be encoded as UTF-8, so they break hashing,
# printing, and exports.
_SURROGATES = re.compile("[\ud800-\udfff]")


def replace_surrogates(text: str) -> str:
    """Return ``text`` with every surrogate code point replaced by U+FFFD."""
    return _SURROGATES.sub("\ufffd", text)


def decode_body(response: httpx.Response, body: bytes) -> str:
    """Decode a response body with the charset the server declared.

    The charset is untrusted. Python accepts names such as ``base64`` or
    ``idna`` that cannot decode a page, so fall back to UTF-8 for those.
    """
    try:
        text = body.decode(response.encoding or "utf-8", errors="replace")
    except (LookupError, ValueError):
        text = body.decode("utf-8", errors="replace")
    return replace_surrogates(text)


def parse_html(markup: str) -> BeautifulSoup:
    """Parse a page into a tree whose text is safe to encode.

    Surrogates can be in the decoded body itself (e.g. a UTF-7 response) or be
    created by the parser from numeric references such as ``&#xD800;``.
    """
    soup = BeautifulSoup(replace_surrogates(markup), "html.parser")
    for node in soup.find_all(string=_SURROGATES):
        node.replace_with(type(node)(replace_surrogates(node)))
    return soup
