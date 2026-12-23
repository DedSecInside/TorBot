import httpx

from torbot.modules.info import (
    execute_all,
    find_bitcoin_addresses,
    find_nano_addresses,
    get_bitcoin_address,
    get_nano_address,
    is_valid_bitcoin_address,
    is_valid_nano_address,
)

# Nano genesis account and the all-zero "burn" account
GENESIS = "nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3"
BURN = "nano_1111111111111111111111111111111111111111111111111111hifc8npp"
# Bitcoin genesis coinbase address
SATOSHI = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"
# P2SH example address from BIP 13 / the Bitcoin wiki
P2SH = "3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"


def test_valid_nano_addresses():
    assert is_valid_nano_address(GENESIS)
    assert is_valid_nano_address(BURN)
    # Legacy prefix, same key and checksum
    assert is_valid_nano_address(GENESIS.replace("nano_", "xrb_"))


def test_invalid_nano_addresses():
    # Checksum character changed
    assert not is_valid_nano_address(GENESIS[:-1] + "4")
    # Key character changed, checksum kept
    assert not is_valid_nano_address(GENESIS.replace("3t6k", "3t6m"))
    # Characters outside the Nano alphabet (l, v, 0, 2)
    assert not is_valid_nano_address("nano_1" + "l" * 59)
    assert not is_valid_nano_address(GENESIS.upper())
    assert not is_valid_nano_address(GENESIS[:-1])
    assert not is_valid_nano_address("")


def test_find_nano_addresses_in_html():
    html = (
        f"<p>Donate: <a href='nano:{GENESIS}?amount=1'>{GENESIS}</a></p>"
        f"<p>again {GENESIS}, burn {BURN}</p>"
        f"<p>broken {GENESIS[:-1]}4 and too long {GENESIS}x</p>"
    )
    assert find_nano_addresses(html) == [GENESIS, BURN]


def test_get_nano_address_reads_the_response(capsys):
    response = httpx.Response(200, text=f"<html><body>XNO: {GENESIS}</body></html>")
    get_nano_address(None, "http://example.onion", response)
    out = capsys.readouterr().out
    assert "XNO FOUND:  1" in out
    assert f"XNO:  {GENESIS}" in out


def test_get_bitcoin_address_reads_the_response(capsys):
    response = httpx.Response(200, text=f"<p>BTC: {SATOSHI}</p>")
    get_bitcoin_address(None, "http://example.onion", response)
    out = capsys.readouterr().out
    assert "BTC FOUND:  1" in out
    assert f"BTC:  {SATOSHI}" in out


def test_execute_all_reports_both(capsys):
    page = f"<html><title>t</title><body>{SATOSHI} {GENESIS}</body></html>"
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=page))
    with httpx.Client(transport=transport) as client:
        execute_all(client, "http://example.onion")
    out = capsys.readouterr().out
    assert "BTC FOUND:  1" in out
    assert "XNO FOUND:  1" in out


def test_valid_bitcoin_addresses():
    assert is_valid_bitcoin_address(SATOSHI)
    assert is_valid_bitcoin_address(P2SH)


def test_invalid_bitcoin_addresses():
    # Last character changed: checksum fails
    assert not is_valid_bitcoin_address(SATOSHI[:-1] + "b")
    # Shape of an address, but not Base58Check
    assert not is_valid_bitcoin_address("1" + "2" * 30)
    assert not is_valid_bitcoin_address("3f9a8c7e6d5b4a3f9e8d7c6b5a4f3e2d")
    assert not is_valid_bitcoin_address("")


def test_find_bitcoin_addresses_skips_lookalikes_and_repeats():
    html = (
        f"<a href='bitcoin:{SATOSHI}'>{SATOSHI}</a> {P2SH}"
        "<img src='/static/3f9a8c7e6d5b4a3f9e8d7c6b5a4f3e2d.png'>"
        f" {SATOSHI[:-1]}b 1{'2' * 30}"
    )
    assert find_bitcoin_addresses(html) == [SATOSHI, P2SH]


def test_get_bitcoin_address_counts_each_address_once(capsys):
    response = httpx.Response(
        200, text=f"<a href='bitcoin:{SATOSHI}'>{SATOSHI}</a>"
    )
    get_bitcoin_address(None, "http://example.onion", response)
    assert "BTC FOUND:  1" in capsys.readouterr().out


def test_addresses_in_url_encoded_links(capsys):
    page = (
        f"<a href='bitcoin%3A{SATOSHI}'>pay</a>"
        f"<a href='nano%3A{GENESIS}%3Famount%3D1'>pay</a>"
    )
    get_bitcoin_address(None, "http://example.onion", page)
    get_nano_address(None, "http://example.onion", page)
    out = capsys.readouterr().out
    assert f"BTC:  {SATOSHI}" in out
    assert f"XNO:  {GENESIS}" in out


def test_address_checks_survive_an_unusable_charset(capsys):
    response = httpx.Response(
        200,
        headers={"Content-Type": "text/html; charset=base64"},
        content=f"<p>{SATOSHI} {GENESIS}</p>".encode(),
    )
    get_bitcoin_address(None, "http://example.onion", response)
    get_nano_address(None, "http://example.onion", response)
    out = capsys.readouterr().out
    assert f"BTC:  {SATOSHI}" in out
    assert f"XNO:  {GENESIS}" in out
