"""
Module that contains methods for collecting all relevant data from links,
and saving data to file.
"""

import re
import httpx
import logging

from urllib.parse import urlsplit
from bs4 import BeautifulSoup
from termcolor import cprint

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

    resp = client.get(url=link)
    soup = parse_html(decode_body(resp, resp.content))
    validation_functions = [
        get_robots_txt,
        get_dot_git,
        get_dot_svn,
        get_intel,
        get_dot_htaccess,
        get_bitcoin_address,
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
        resp = client.get(url=link)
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


def get_robots_txt(client: httpx.Client, target: str, response: str) -> None:
    """Check link for Robot.txt, and if found, add link to robots dataset.

    Args:
        target (str): URL to be checked.
        response (object): Response object containing data to check.
    """
    cprint("[*]Checking for Robots.txt", "yellow")
    url = target
    target = "{0.scheme}://{0.netloc}/".format(urlsplit(url))
    client.get(target + "robots.txt")
    print(target + "robots.txt")

    matches = re.findall(r"Allow: (.*)|Disallow: (.*)", decode_body(response, response.content))
    for match in matches:
        match = "".join(match)
        if "*" not in match:
            url = target + match
            robots.add(url)
        cprint("Robots.txt found", "blue")
        print(robots)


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
    resp = client.get(target + "/.git/config")
    if resp.status_code != 404:
        cprint("Alert!", "red")
        cprint(".git folder exposed publicly", "red")
    else:
        cprint("NO .git folder found", "blue")


def get_bitcoin_address(client: httpx.Client, target: str, response: str) -> None:
    """Check link for Bitcoin addresses, and if found, print.

    Args:
        target (str): URL to be checked.
        response (object): Response object containing data to check.
    """
    bitcoins = re.findall(r"^[13][a-km-zA-HJ-NP-Z1-9]{25,34}$", response)
    print("BTC FOUND: ", len(bitcoins))
    for bitcoin in bitcoins:
        print("BTC: ", bitcoin)


def get_dot_svn(client: httpx.Client, target: str, response: str) -> None:
    """Check link for .svn folders exposed on public domain=.

    Args:
        target (str): URL to be checked.
        response (object): Response object containing data to check.
    """
    cprint("[*]Checking for .svn folder", "yellow")
    url = target
    target = "{0.scheme}://{0.netloc}/".format(urlsplit(url))
    resp = client.get(target + "/.svn/entries")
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
    resp = client.get(target + "/.htaccess")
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
