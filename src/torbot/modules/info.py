"""
Module that contains methods for collecting all relevant data from links,
and saving data to file.
"""

import hashlib
import re
import httpx
import logging

from urllib.parse import unquote, urlsplit
from bs4 import BeautifulSoup
from termcolor import cprint

from torbot.modules.fetch import RequestError, fetch_response, probe
from torbot.modules.linktree import LinkTree
from torbot.modules.parsing import decode_body, parse_html

keys = set()  # high entropy strings, prolly secret keys
files = set()  # pdf, css, png etc.
intel = set()  # emails, website accounts, aws buckets etc.
robots = set()  # entries of robots.txt
custom = set()  # string extracted by custom regex pattern
failed = set()  # urls that photon failed to crawl
scripts = set()  # javascript files
external = set()  # urls that don't belong to the target i.e. out-of-scope
fuzzable = set()  # urls that have get params in them e.g. example.com/page.php?id=2
endpoints = set()  # urls found from javascript files
processed = set()  # urls that have been crawled

INTEL_TOKEN = re.compile(r"[\w.@-]+")

everything = []
bad_intel = set()  # unclean intel urls
bad_scripts = set()  # unclean javascript file urls
datasets = [
    files,
    intel,
    robots,
    custom,
    failed,
    scripts,
    external,
    fuzzable,
    endpoints,
    keys,
]
dataset_names = [
    "files",
    "intel",
    "robots",
    "custom",
    "failed",
    "scripts",
    "external",
    "fuzzable",
    "endpoints",
    "keys",
]


def execute_all(
    client: httpx.Client, link: str, *, display_status: bool = False
) -> None:
    """Initialise datasets and functions to retrieve data, and execute
    each for a given link.

    Args:
        link (str): Link to be interogated.
        display_status (bool, optional): Whether to print connection
            attempts to terminal.
    """

    resp = fetch_response(client, link)
    soup = parse_html(decode_body(resp, resp.content))
    validation_functions = [
        get_robots_txt,
        get_dot_git,
        get_dot_svn,
        get_intel,
        get_dot_htaccess,
        get_bitcoin_address,
        get_nano_address,
    ]
    for validate_func in validation_functions:
        try:
            validate_func(client, link, resp)
        except Exception as e:
            logging.debug(e)
            cprint("Error", "red")

    display_webpage_description(soup)
    # display_headers(response)


def fetch_html(
    client: httpx.Client, link: str, tree: LinkTree, save_html: bool = False
) -> None:
    html = tree.root_html if link == tree.root else None
    if html is None:
        resp = fetch_response(client, link)
        html = decode_body(resp, resp.content)
    soup = parse_html(html)

    if save_html is False:
        print(f"""
            HTML file
              {soup}
        """)
    else:  # save_html is True
        file_name = tree._get_tree_file_name()
        print(f"SAVED to {file_name}.html\n\n")
        with open(f"{file_name}.html", "w+") as f:
            f.write(str(soup))


def display_headers(response):
    """Print all headers in response object.

    Args:
        response (object): Response object.
    """
    print(
        """
          RESPONSE HEADERS
          __________________
          """
    )
    for key, val in response.headers.items():
        print("*", key, ":", val)


ROBOTS_RULE = re.compile(r"^[ \t]*(?:allow|disallow)[ \t]*:[ \t]*([^#\s]*)", re.I | re.M)


def printable(text: str) -> str:
    """``text`` without control characters, so a hostile site cannot inject
    terminal escape sequences (ESC, or 8-bit ones such as U+009B) into the output."""
    return "".join(ch for ch in text if ch.isprintable())


def find_robots_paths(text: str) -> list[str]:
    """Paths named by ``Allow``/``Disallow`` rules in a robots.txt body.

    Field names are matched case-insensitively, as robots.txt allows
    (RFC 9309). Comments, empty rules and wildcard rules are left out.
    Paths are returned once each, in order of appearance.
    """
    found = {}
    # RFC 9309 also allows a bare CR as a line ending.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    for path in ROBOTS_RULE.findall(text):
        path = printable(path)
        if path and "*" not in path:
            found[path] = None
    return list(found)


def get_robots_txt(
    client: httpx.Client, target: str, response: httpx.Response
) -> None:
    """Fetch the site's robots.txt and add the URLs of its rules to the
    robots dataset.

    The body is read with the crawl byte limit and redirects are not
    followed, like every other request to a crawled site.

    Args:
        target (str): URL to be checked.
        response (object): Response for the page itself (not used; kept so
            every check has the same signature).
    """
    cprint("[*]Checking for Robots.txt", "yellow")
    base = "{0.scheme}://{0.netloc}".format(urlsplit(target))
    robots_url = base + "/robots.txt"
    print(robots_url)
    try:
        robots_resp = fetch_response(client, robots_url)
    except RequestError as error:
        cprint(f"Robots.txt not read: {error}", "blue")
        return
    if robots_resp.is_redirect:
        location = printable(robots_resp.headers.get("location", "another address"))
        cprint(f"Robots.txt redirects to {location}; not followed", "blue")
        return
    if robots_resp.status_code != 200:
        cprint("NO Robots.txt found", "blue")
        return

    paths = find_robots_paths(decode_body(robots_resp, robots_resp.content))
    cprint("Robots.txt found", "blue")
    for path in paths:
        robots.add(base + "/" + path.lstrip("/"))
    print("ROBOTS ENTRIES: ", len(paths))
    for path in paths:
        print("ROBOTS: ", base + "/" + path.lstrip("/"))


def find_intel(text: str) -> list[str]:
    """Email addresses and AWS hosts in a page, in order of appearance.

    Splits the page into tokens and checks each one, which stays linear on
    long untrusted input.
    """
    found = {}
    for token in INTEL_TOKEN.findall(text):
        token = token.strip(".-")
        local, at, domain = token.partition("@")
        is_email = bool(local) and "." in domain and "@" not in domain
        is_aws_host = not at and token.lower().endswith(".amazonaws.com")
        if is_email or is_aws_host:
            found[token] = None
    return list(found)


def get_intel(client: httpx.Client, url: str, response: httpx.Response) -> None:
    """Check link for intel, and if found, add it to the intel dataset and
    print it: email addresses and AWS hosts such as S3 buckets.

    Args:
        url (str): URL to be checked.
        response (httpx.Response): Response object containing data to check.
    """
    matches = find_intel(decode_body(response, response.content))
    intel.update(matches)
    print("INTEL FOUND: ", len(matches))
    for match in matches:
        print("INTEL: ", match)


def get_dot_git(client: httpx.Client, target: str, response: str) -> None:
    """Check link for .git folders exposed on public domain.

    Args:
        target (str): URL to be checked.
        response (object): Response object containing data to check.
    """
    cprint("[*]Checking for .git folder", "yellow")
    url = target
    target = "{0.scheme}://{0.netloc}/".format(urlsplit(url))
    resp = probe(client, target + "/.git/config")
    if resp.status_code != 404:
        cprint("Alert!", "red")
        cprint(".git folder exposed publicly", "red")
    else:
        cprint("NO .git folder found", "blue")


def _response_text(response: httpx.Response | str) -> str:
    """Page text from an httpx response, or the string itself.

    The body is decoded with ``decode_body``, so an unusable declared
    charset does not stop the address checks. Percent-escapes are decoded,
    so an address that only appears in an encoded link
    (``bitcoin%3A1A1z...``, ``nano%3Anano_...``) is found too.
    """
    text = (
        decode_body(response, response.content)
        if isinstance(response, httpx.Response)
        else str(response)
    )
    return unquote(text)


BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
BITCOIN_ADDRESS = re.compile(
    r"(?<![A-Za-z0-9])[13][a-km-zA-HJ-NP-Z1-9]{25,34}(?![A-Za-z0-9])"
)


def is_valid_bitcoin_address(address: str) -> bool:
    """Check a legacy Bitcoin address (P2PKH or P2SH): Base58Check.

    The decoded address is 25 bytes: a version byte (0x00 for addresses
    starting with 1, 0x05 for 3), the 20-byte hash, then the first 4 bytes
    of the double SHA-256 of the first 21 bytes.
    """
    if not BITCOIN_ADDRESS.fullmatch(address):
        return False
    value = 0
    for char in address:
        value = value * 58 + BASE58_ALPHABET.index(char)
    leading_zeros = len(address) - len(address.lstrip("1"))
    body = value.to_bytes((value.bit_length() + 7) // 8, "big") if value else b""
    raw = b"\x00" * leading_zeros + body
    if len(raw) != 25 or raw[0] not in (0x00, 0x05):
        return False
    digest = hashlib.sha256(hashlib.sha256(raw[:21]).digest()).digest()
    return digest[:4] == raw[21:]


BECH32_CHARSET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
# One case only: BIP 173 forbids mixed case. The data part after "bc1" is
# 11 to 71 characters: a witness version, a 2- to 40-byte program and a
# 6-character checksum.
SEGWIT_ADDRESS = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?:bc1[02-9ac-hj-np-z]{11,71}|BC1[02-9AC-HJ-NP-Z]{11,71})"
    r"(?![A-Za-z0-9])"
)
BECH32_CONST = 1
BECH32M_CONST = 0x2BC830A3


def _bech32_polymod(values: list[int]) -> int:
    generator = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)
    checksum = 1
    for value in values:
        top = checksum >> 25
        checksum = (checksum & 0x1FFFFFF) << 5 ^ value
        for i in range(5):
            checksum ^= generator[i] if (top >> i) & 1 else 0
    return checksum


def is_valid_segwit_address(address: str) -> bool:
    """Check a native SegWit Bitcoin address (bc1...): BIP 173 and BIP 350.

    Version 0 (P2WPKH, P2WSH) must use the bech32 checksum and a 20- or
    32-byte program; versions 1 to 16 (Taproot and later) must use bech32m
    and a 2- to 40-byte program.
    """
    if not SEGWIT_ADDRESS.fullmatch(address):
        return False
    data = [BECH32_CHARSET.index(char) for char in address[3:].lower()]
    hrp = [ord(char) >> 5 for char in "bc"] + [0] + [ord(char) & 31 for char in "bc"]
    const = _bech32_polymod(hrp + data)
    version, program5 = data[0], data[1:-6]
    if version > 16:
        return False
    if const != (BECH32_CONST if version == 0 else BECH32M_CONST):
        return False
    acc = bits = 0
    program = []
    for value in program5:
        acc = (acc << 5) | value
        bits += 5
        if bits >= 8:
            bits -= 8
            program.append((acc >> bits) & 0xFF)
    if bits >= 5 or (acc << (8 - bits)) & 0xFF:
        return False
    if not 2 <= len(program) <= 40:
        return False
    return version != 0 or len(program) in (20, 32)


def _unique(addresses, is_valid) -> list[str]:
    """Valid addresses, each once, in the order given."""
    seen = set()
    found = []
    for address in addresses:
        if address not in seen:
            seen.add(address)
            if is_valid(address):
                found.append(address)
    return found


def find_bitcoin_addresses(text: str) -> list[str]:
    """Bitcoin addresses in a page, valid checksum only, in order of appearance.

    Legacy (1..., 3...) and native SegWit (bc1...) addresses are found. A
    SegWit address is reported in lower case, so ``BC1Q...`` and ``bc1q...``
    count once.
    """
    matches = sorted(
        [(m.start(), m.group()) for m in BITCOIN_ADDRESS.finditer(text)]
        + [(m.start(), m.group().lower()) for m in SEGWIT_ADDRESS.finditer(text)]
    )
    return _unique((address for _, address in matches), _is_valid_bitcoin)


def _is_valid_bitcoin(address: str) -> bool:
    if address.startswith("bc1"):
        return is_valid_segwit_address(address)
    return is_valid_bitcoin_address(address)


def get_bitcoin_address(
    client: httpx.Client, target: str, response: httpx.Response | str
) -> None:
    """Check link for Bitcoin addresses, and if found, print.

    Only addresses with a valid checksum (Base58Check, or bech32/bech32m for
    bc1 addresses) are reported, each once.

    Args:
        target (str): URL to be checked.
        response (object): Response object containing data to check.
    """
    bitcoins = find_bitcoin_addresses(_response_text(response))
    print("BTC FOUND: ", len(bitcoins))
    for bitcoin in bitcoins:
        print("BTC: ", bitcoin)


NANO_ALPHABET = "13456789abcdefghijkmnopqrstuwxyz"
NANO_ADDRESS = re.compile(
    r"(?<![A-Za-z0-9_])(?:nano|xrb)_[13][13-9a-km-uw-z]{59}(?![A-Za-z0-9_])"
)


def _nano_base32_decode(text: str) -> int:
    value = 0
    for char in text:
        value = (value << 5) | NANO_ALPHABET.index(char)
    return value


def is_valid_nano_address(address: str) -> bool:
    """Check a Nano (XNO) address: format and blake2b checksum.

    The 60 characters after the prefix hold 4 zero bits and the 256-bit
    public key (52 characters), then a 40-bit checksum (8 characters): the
    5-byte blake2b hash of the public key, byte-reversed.
    """
    if not NANO_ADDRESS.fullmatch(address):
        return False
    body = address.split("_", 1)[1]
    key = _nano_base32_decode(body[:52]).to_bytes(32, "big")
    checksum = _nano_base32_decode(body[52:]).to_bytes(5, "big")
    return hashlib.blake2b(key, digest_size=5).digest()[::-1] == checksum


def find_nano_addresses(text: str) -> list[str]:
    """Nano addresses in a page, valid checksum only, in order of appearance."""
    return _unique(NANO_ADDRESS.findall(text), is_valid_nano_address)


def get_nano_address(
    client: httpx.Client, target: str, response: httpx.Response | str
) -> None:
    """Check link for Nano (XNO) addresses, and if found, print.

    Only addresses whose checksum matches are reported, so random strings
    that happen to look like an address are left out. Nothing is looked up.

    Args:
        target (str): URL to be checked.
        response (object): Response object containing data to check.
    """
    addresses = find_nano_addresses(_response_text(response))
    print("XNO FOUND: ", len(addresses))
    for address in addresses:
        print("XNO: ", address)


def get_dot_svn(client: httpx.Client, target: str, response: str) -> None:
    """Check link for .svn folders exposed on public domain=.

    Args:
        target (str): URL to be checked.
        response (object): Response object containing data to check.
    """
    cprint("[*]Checking for .svn folder", "yellow")
    url = target
    target = "{0.scheme}://{0.netloc}/".format(urlsplit(url))
    resp = probe(client, target + "/.svn/entries")
    if resp.status_code != 404:
        cprint("Alert!", "red")
        cprint(".SVN folder exposed publicly", "red")
    else:
        cprint("NO .SVN folder found", "blue")


def get_dot_htaccess(client: httpx.Client, target: str, response: str) -> None:
    """Check link for .htaccess files on public domain.

    Args:
        target (str): URL to be checked.
        response (object): Response object containing data to check.
    """
    cprint("[*]Checking for .htaccess", "yellow")
    url = target
    target = "{0.scheme}://{0.netloc}/".format(urlsplit(url))
    resp = probe(client, target + "/.htaccess")
    if resp.status_code == 403:
        cprint("403 Forbidden", "blue")
    elif resp.status_code != 404 and resp.status_code != 500:
        cprint("Alert!!", "blue")
        cprint(".htaccess file found!", "blue")
    else:
        cprint("Response", "blue")
        cprint(resp, "blue")


def display_webpage_description(soup: BeautifulSoup) -> None:
    """Print all meta tags found in page.

    Args:
        soup (object): Processed HTML object.
    """
    cprint("[*]Checking for meta tag", "yellow")
    metatags = soup.find_all("meta")
    for meta in metatags:
        print("Meta : ", meta)


def writer(datasets, dataset_names, output_dir):
    """Write content of all datasets to file.

    Args:
        datasets (list): List of datasets containing relevant content.
        dataset_names (list): Identifiers for each dataset.
        output_dir (str): Path where data file should be saved.
    """
    for dataset, dataset_name in zip(datasets, dataset_names):
        if dataset:
            filepath = output_dir + "/" + dataset_name + ".txt"

            with open(filepath, "w+", encoding="utf8") as f:
                f.write(str("\n".join(dataset)))
                f.write("\n")
            # else:
            #     with open(filepath, 'w+') as f:
            #         joined = '\n'.join(dataset)
            #         f.write(str(joined.encode('utf-8')))
            #         f.write('\n')
