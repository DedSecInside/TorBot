import time

import httpx

from torbot.modules.info import execute_all, find_intel


def test_finds_emails_and_aws_hosts_once():
    page = (
        "<a href='mailto:admin@example.com'>admin@example.com</a>. "
        "Write to sales.team@shop.example.org. "
        "<img src='https://my-bucket.s3.amazonaws.com/a.png'>"
    )
    assert find_intel(page) == [
        "admin@example.com",
        "sales.team@shop.example.org",
        "my-bucket.s3.amazonaws.com",
    ]


def test_ignores_incomplete_matches():
    assert find_intel("@handle user@localhost a@@b.com amazonaws.com") == []


def test_long_tokens_are_scanned_quickly():
    started = time.monotonic()
    assert find_intel("s" * 1_000_000 + " " + "a." * 500_000) == []
    assert time.monotonic() - started < 5


def test_execute_all_prints_intel(capsys):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, text="<p>admin@example.com</p>")
    )
    with httpx.Client(transport=transport) as client:
        execute_all(client, "http://example.onion")
    out = capsys.readouterr().out
    assert "INTEL FOUND:  1" in out
    assert "INTEL:  admin@example.com" in out
