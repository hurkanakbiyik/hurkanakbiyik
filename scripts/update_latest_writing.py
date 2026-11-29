#!/usr/bin/env python3
"""Fill the "Latest writing" section of README.md from the blog's RSS feed.

Only the text between the two marker comments is replaced. On any problem
(network error, feed that does not parse, no usable items, missing markers)
the README is left exactly as it is and the script exits with status 1.

Standard library only. Usage:
    python3 scripts/update_latest_writing.py
    python3 scripts/update_latest_writing.py --feed-file saved.xml --readme README.md
"""

import argparse
import os
import re
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from datetime import timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

FEED_URL = "https://hurricane.dev/blog/rss.xml"
LINK_PREFIX = "https://hurricane.dev/"
START = "<!-- latest-writing:start -->"
END = "<!-- latest-writing:end -->"
MAX_POSTS = 3
MAX_FEED_BYTES = 2_000_000
MAX_TITLE_CHARS = 200
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
# Characters allowed in an accepted link. Anything else (spaces, brackets,
# parentheses, quotes) could break the Markdown link, so the item is skipped.
SAFE_LINK = re.compile(r"^https://hurricane\.dev/[A-Za-z0-9\-._~/%?=&#+]*$")
# Characters that have a meaning in Markdown link text or inline HTML.
MD_SPECIAL = re.compile(r"([\\`*_\[\]<>&!#|])")


class UpdateError(Exception):
    """A problem that must leave the README untouched."""


def fetch_feed(url):
    request = urllib.request.Request(url, headers={"User-Agent": "profile-readme-updater"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read(MAX_FEED_BYTES + 1)
    except Exception as exc:  # network errors, HTTP errors, timeouts
        raise UpdateError(f"could not fetch the feed {url}: {exc}") from exc
    if len(data) > MAX_FEED_BYTES:
        raise UpdateError("the feed is larger than expected")
    return data


def clean_title(raw):
    title = " ".join((raw or "").split())  # drops line breaks and extra spaces
    title = "".join(ch for ch in title if ch.isprintable())
    if len(title) > MAX_TITLE_CHARS:
        title = title[:MAX_TITLE_CHARS].rstrip() + "..."
    return MD_SPECIAL.sub(r"\\\1", title)


def parse_items(data):
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise UpdateError(f"the feed does not parse as XML: {exc}") from exc
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise UpdateError("the feed is not an RSS 2.0 document")

    posts = []
    for item in channel.findall("item"):
        title = clean_title(item.findtext("title"))
        link = (item.findtext("link") or "").strip()
        date_text = (item.findtext("pubDate") or "").strip()
        if not title or not link.startswith(LINK_PREFIX) or not SAFE_LINK.match(link):
            print(f"skipping an item with a missing title or an unaccepted link: {link!r}",
                  file=sys.stderr)
            continue
        try:
            published = parsedate_to_datetime(date_text)
        except (TypeError, ValueError):
            print(f"skipping an item with a bad date: {link}", file=sys.stderr)
            continue
        posts.append((published, title, link))

    if not posts:
        raise UpdateError("the feed has no usable items")
    posts.sort(key=lambda post: post[0].replace(tzinfo=post[0].tzinfo or timezone.utc),
               reverse=True)
    return posts[:MAX_POSTS]


def render(posts):
    lines = []
    for published, title, link in posts:
        date = f"{published.day} {MONTHS[published.month - 1]} {published.year}"
        lines.append(f"- [{title}]({link}) · {date}")
    return "\n".join(lines)


def replace_section(readme, block):
    if readme.count(START) != 1 or readme.count(END) != 1:
        raise UpdateError("the README must contain each marker exactly once")
    start, end = readme.index(START), readme.index(END)
    if end < start:
        raise UpdateError("the end marker comes before the start marker")
    return f"{readme[:start]}{START}\n{block}\n{END}{readme[end + len(END):]}"


def write_atomically(path, text):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".readme-")
    try:
        os.chmod(tmp, path.stat().st_mode & 0o777)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def main():
    repo_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--readme", type=Path, default=repo_root / "README.md")
    parser.add_argument("--feed-url", default=FEED_URL)
    parser.add_argument("--feed-file", type=Path, help="read a saved feed instead of fetching")
    args = parser.parse_args()

    try:
        with open(args.readme, encoding="utf-8", newline="") as handle:
            readme = handle.read()
        replace_section(readme, "")  # check the markers before fetching anything
        data = args.feed_file.read_bytes() if args.feed_file else fetch_feed(args.feed_url)
        updated = replace_section(readme, render(parse_items(data)))
    except (UpdateError, OSError) as exc:
        print(f"README left unchanged: {exc}", file=sys.stderr)
        return 1

    if updated == readme:
        print("README is already up to date.")
        return 0
    write_atomically(args.readme, updated)
    print(f"README updated in {args.readme.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
