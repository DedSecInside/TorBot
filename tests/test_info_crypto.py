import httpx

from torbot.modules.info import (
    execute_all,
    find_nano_addresses,
    get_bitcoin_address,
    get_nano_address,
    is_valid_nano_address,
)

# Nano genesis account and the all-zero "burn" account
GENESIS = "nano_3t6k35gi95xu6tergt6p69ck76ogmitsa8mnijtpxm9fkcm736xtoncuohr3"
BURN = "nano_1111111111111111111111111111111111111111111111111111hifc8npp"
# Bitcoin genesis coinbase address
SATOSHI = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"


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
