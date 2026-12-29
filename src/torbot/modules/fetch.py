"""
Requests to untrusted sites, with a limit on how much of a response is read.
"""
import httpx

MAX_RESPONSE_BYTES = 1024 * 1024


class RequestError(Exception):
    """Raised when a page request fails during crawling."""


def fetch_response(
    client: httpx.Client, url: str, max_bytes: int = MAX_RESPONSE_BYTES
) -> httpx.Response:
    """GET ``url`` and return the response with its body read.

    Redirects are not followed. Raises ``RequestError`` for a body over
    ``max_bytes`` or one the server compressed although it was asked not to,
    without reading the rest.
    """
    with client.stream(
        "GET", url, headers={"Accept-Encoding": "identity"}, follow_redirects=False
    ) as response:
        # Reject unsolicited compression before HTTPX can inflate a chunk.
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise RequestError("unsupported compressed response")
        body = bytearray()
        for chunk in response.iter_bytes():
            if len(chunk) > max_bytes - len(body):
                raise RequestError("response exceeds crawl byte limit")
            body.extend(chunk)
        return httpx.Response(
            response.status_code,
            headers=response.headers,
            content=bytes(body),
        )


def probe(client: httpx.Client, url: str) -> httpx.Response:
    """GET ``url`` and return the response without reading its body.

    For checks that only need the status. Redirects are not followed.
    """
    with client.stream("GET", url, follow_redirects=False) as response:
        return response
