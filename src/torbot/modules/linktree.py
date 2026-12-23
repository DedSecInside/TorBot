"""
Module is used for analyzing link relationships
"""
import hashlib
import http.client
import json
import logging
import os
import re
from collections import deque
from datetime import datetime, timezone
from time import monotonic
from urllib import parse

import httpx
import phonenumbers
import validators
from bs4 import BeautifulSoup
from tabulate import tabulate
from treelib import Node, Tree

from .color import color
from .config import project_root_directory
from .nlp.main import classify
from .parsing import parse_html, replace_surrogates


class RequestError(Exception):
    """Raised when a page request fails during crawling."""


class LinkNode(Node):
    def __init__(
        self,
        title: str,
        url: str,
        status: int,
        classification: str,
        accuracy: float,
        numbers: list[str],
        emails: list[str],
        text: str = "",
    ):
        super().__init__()
        self.identifier = url
        self.tag = title
        self.status = status
        self.classification = classification
        self.accuracy = accuracy
        self.numbers = numbers
        self.emails = emails
        self.text = text
        self.content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()


class LinkTree(Tree):
    MAX_PAGES = 100
    MAX_RESPONSE_BYTES = 1024 * 1024

    def __init__(self, url: str, depth: int, client: httpx.Client) -> None:
        super().__init__()
        self._url = url
        self._depth = depth
        self._client = client
        self.root_html: str | None = None
        self.crawl_failures: list[dict] = []

    def load(self) -> None:
        from torbot.crawl_result import failed_page

        if self.root is not None:
            return
        self.crawl_started_at = datetime.now(timezone.utc)
        self.crawl_started_monotonic = monotonic()
        pending = deque([(self._url, None, 0)])
        # Reserve a slot before enqueueing, including for requests that later fail.
        visited = {self._request_key(self._url)}
        while pending:
            url, parent, depth = pending.popleft()
            try:
                html, status = self._fetch_page(url)
            except RequestError as exc:
                if parent is None:
                    raise
                self.crawl_failures.append(failed_page(url, parent, depth, exc))
                continue

            soup = parse_html(html)
            title = soup.title.text.strip() if soup.title else parse_hostname(url)
            classification, accuracy = classify(html)
            children = []
            if depth < self._depth and len(visited) < self.MAX_PAGES:
                children = parse_links(soup)
            text = extract_visible_text(soup)
            data = LinkNode(
                title, url, status, classification, accuracy,
                parse_phone_numbers(soup), parse_emails(soup), text,
            )
            self.create_node(title, identifier=url, parent=parent, data=data)
            if parent is None:
                self.root_html = html

            for child in children:
                key = self._request_key(child)
                if key in visited:
                    continue
                visited.add(key)
                pending.append((child, url, depth + 1))
                if len(visited) >= self.MAX_PAGES:
                    break

    @staticmethod
    def _request_key(url: str) -> httpx.URL | str:
        # HTTPX normalizes host and port. raw_path preserves path escapes and
        # query strings while treating an empty HTTP path as "/".
        try:
            target = httpx.URL(url)
        except httpx.InvalidURL:
            return url
        return target.copy_with(fragment=None, raw_path=target.raw_path)

    def _fetch_page(self, url: str) -> tuple[str, int]:
        try:
            with self._client.stream(
                "GET", url, headers={"Accept-Encoding": "identity"}, follow_redirects=False
            ) as response:
                # Reject unsolicited compression before HTTPX can inflate a chunk.
                if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                    raise RequestError("unsupported compressed response")
                body = bytearray()
                for chunk in response.iter_bytes():
                    if len(chunk) > self.MAX_RESPONSE_BYTES - len(body):
                        raise RequestError("response exceeds crawl byte limit")
                    body.extend(chunk)
                if not body:
                    raise RequestError("empty response")
                encoding = response.encoding or "utf-8"
                html = body.decode(encoding, errors="replace")
                return replace_surrogates(html), response.status_code
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            logging.warning("Skipping URL %s due to request error: %s", url, exc)
            raise RequestError(str(exc)) from exc

    def to_crawl_result(
        self,
        *,
        uses_tor: bool,
        terminal_status: str = "completed",
        include_text: bool = False,
    ) -> dict:
        """Return the shared versioned crawl-result representation.

        This is additive: ``saveJSON`` and the human-readable CLI views retain
        their existing legacy behavior.
        """
        from torbot.crawl_result import CrawlResultAdapter

        return CrawlResultAdapter(self, uses_tor=uses_tor).result(
            terminal_status=terminal_status,
            include_text=include_text,
        )

    def _get_tree_file_name(self) -> str:
        root_id = self.root
        root_node = self.get_node(root_id)
        if root_node is None:
            raise Exception("no root node can be found.")

        # Page titles are untrusted text, never filesystem paths. Use a portable
        # filename component and bound its size before adding the export suffix.
        title = re.sub(r"[^A-Za-z0-9 _.-]", "_", str(root_node.tag))
        title = title.strip(" .")[:120].rstrip(" .") or "untitled"
        # Windows treats these names as devices even when an extension is added.
        if title.split(".", 1)[0].upper() in {
            "CON", "PRN", "AUX", "NUL",
            *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10)),
        }:
            title = f"_{title}"
        return os.path.join(
            project_root_directory, f"{title} - Depth {self._depth}"
        )

    def save(self) -> None:
        """
        Saves the tree to the current working directory under the given file name.
        """
        file_name = self._get_tree_file_name()
        self.save2file(f"{file_name}.txt")

    def saveJSON(self) -> None:
        """
        Saves the tree to the current working directory under the given file name in JSON.
        """
        json_data = self._to_json()
        file_name = self._get_tree_file_name()
        with open(f"{file_name}.json", "w+") as f:
            f.write(json_data)

    def _to_json(self) -> str:
        json_data = self.to_json()
        return json.dumps(json.loads(json_data), indent=2)

    def showJSON(self) -> None:
        """
        Prints tree to console as JSON
        """
        print(self._to_json())

    def showTable(self) -> None:
        """
        Prints the status of a link based on it's connection status
        """
        nodes = self.all_nodes_itr()
        table_data = []

        def insert(node, color_code):
            status = str(node.data.status)
            code = http.client.responses[node.data.status]
            status_message = f"{status} {code}"
            table_data.append(
                [
                    node.tag,
                    node.identifier,
                    color(status_message, color_code),
                    node.data.numbers,
                    node.data.emails,
                    node.data.classification,
                ]
            )

        for node in nodes:
            status_code = node.data.status
            if 200 <= status_code < 300:
                insert(node, "green")
            elif 300 <= status_code < 400:
                insert(node, "yellow")
            else:
                insert(node, "red")

        headers = ["Title", "URL", "Status", "Phone Numbers", "Emails", "Category"]
        table = tabulate(table_data, headers=headers)
        print(table)


def parse_hostname(url: str) -> str:
    hostname = parse.urlsplit(url).hostname
    if hostname is not None:
        return hostname

    raise Exception("unable to parse hostname from URL")


def extract_visible_text(soup: BeautifulSoup, *, limit: int = 50_000) -> str:
    """Return bounded visible page text without scripts, styles, or markup."""
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    return text[:limit]


def parse_links(html: str | BeautifulSoup, base_url: str | None = None) -> list[str]:
    """
    Finds all anchor tags and parses the href attribute.

    Relative links are resolved against the page URL when a base URL is provided.
    Only absolute http(s) links are returned.
    """
    soup = html if isinstance(html, BeautifulSoup) else BeautifulSoup(html, "html.parser")
    links = []
    for tag in soup.find_all("a"):
        href = tag.get("href")
        if not href or not isinstance(href, str):
            continue

        cleaned_href = href.strip()
        if not cleaned_href or cleaned_href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue

        if base_url:
            resolved = parse.urljoin(base_url, cleaned_href)
        else:
            resolved = cleaned_href

        if validators.url(resolved) and resolved.startswith(("http://", "https://")):
            links.append(resolved)
        elif base_url and validators.url(cleaned_href):
            links.append(cleaned_href)

    return links


def parse_emails(soup: BeautifulSoup) -> list[str]:
    """
    Finds all anchor tags and parses the email href attributes.
    example attribute: `mailto:example@example.com`
    """
    tags = soup.find_all("a")

    emails = set()
    for tag in tags:
        if tag.has_attr("href") and "mailto:" in tag["href"]:
            email = tag["href"].split("mailto:", 1)[1]
            if validators.email(email):
                emails.add(email)

    return list(emails)


def parse_phone_numbers(soup: BeautifulSoup) -> list[str]:
    """
    Finds all anchor tags and parses the href attribute.
    example attribute: `tel:+45651112331` or possiby the href attribute itself.
    """
    tags = soup.find_all("a")
    numbers = set()

    def validate_phone_number(phone_number: str) -> bool:
        try:
            possible_number = phonenumbers.parse(phone_number)
            return phonenumbers.is_possible_number(possible_number)
        except phonenumbers.NumberParseException:
            return False

    for tag in tags:
        if tag.has_attr("href") and "tel:" in tag["href"]:
            number = tag["href"].split("tel:", 1)[1]
            if validate_phone_number(number):
                numbers.add(number)

    return list(numbers)
