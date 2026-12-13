"""Turn one saved RBI page (HTML) into clean fields.

This file never touches the internet or the database:
HTML goes in, a ParsedDocument comes out.

Show what it reads from every saved page:
    python -m app.parser data/raw
"""

import hashlib
import re
import sys
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from bs4 import BeautifulSoup
from bs4.element import NavigableString

ISSUER = "Reserve Bank of India"

# RBI/2026-27/320   RBI/2026-2027/269   RBI/FED/2026-27/298
REFERENCE = re.compile(
    r"RBI/"
    r"(?:(?P<dept>[A-Z]+)/)?"       # department code, only on some documents
    r"(?P<start>\d{4})-"            # financial year starts: 2026
    r"(?P<end>\d{4}|\d{2})/"        # financial year ends: 2027 or 27
    r"(?P<serial>\d+)"
)
SERIES = re.compile(
    r"^.*(?:A\.P\. \(DIR Series\) Circular|Master Direction).*No.*$", re.MULTILINE
)
DATE_PATTERN = (
    r"(?:January|February|March|April|May|June|July|August|September"
    r"|October|November|December) \d{1,2}, \d{4}"
)
DATE = re.compile(DATE_PATTERN)
UPDATED_ON = re.compile(rf"Updated as on ({DATE_PATTERN})")
TITLE_UPDATE_NOTE = re.compile(r"\s*\(\s*Updated as on [^)]*\)\s*$")
GREETING = re.compile(r"Madam\s*/\s*Sir")

BLOCK_TAGS = ["p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6"]


class ParseError(ValueError):
    """The page does not look like an RBI circular. Stop; never store a guess."""


@dataclass(frozen=True)
class ParsedDocument:
    # goes into the documents table
    identity_key: str
    issuer: str
    reference_no: str
    series_no: str | None
    title: str
    issue_date: date
    # goes into the document_versions table
    source_updated_on: date | None
    extracted_text: str
    content_hash: str


def parse_reference(text: str) -> tuple[str, str] | None:
    """Return (reference as printed, normalised key), or None if there is none."""
    match = REFERENCE.search(text)
    if match is None:
        return None
    year = f"{match['start']}-{match['end'][-2:]}"
    parts = ["RBI", match["dept"], year, match["serial"]]
    return match.group(), ":".join(part for part in parts if part)


def to_date(text: str) -> date:
    return datetime.strptime(text, "%B %d, %Y").date()


def html_to_text(element) -> str:
    """Readable text, one line per paragraph or table row. Modifies element."""
    # 1. Line breaks in the HTML source mean nothing, so flatten them.
    for string in element.find_all(string=True):
        if type(string) is NavigableString:     # skips HTML comments
            string.replace_with(re.sub(r"\s+", " ", string))
    # 2. Footnote markers: "USD 5<sup>4</sup>" must not become "USD 54".
    for sup in element.find_all("sup"):
        if sup.get_text().strip().isdigit():
            sup.replace_with(f" [{sup.get_text().strip()}] ")
    # 3. Add line breaks where a browser would show them.
    for br in element.find_all("br"):
        br.replace_with("\n")
    for cell in element.find_all(["td", "th"]):
        cell.append(" ")
    for block in element.find_all(BLOCK_TAGS):
        block.insert(0, "\n")
        block.append("\n")
    # 4. Tidy spaces and drop empty lines.
    text = unicodedata.normalize("NFC", element.get_text())
    lines = (re.sub(r"\s+", " ", line).strip() for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def hash_text(text: str) -> str:
    """Fingerprint of the words only; spacing and line breaks are ignored."""
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


def parse_document(html: bytes | str) -> ParsedDocument:
    soup = BeautifulSoup(html, "html.parser")

    # The document sits in the first table.tablebg; menus and footer are outside.
    content = soup.select_one("table.tablebg")
    if content is None:
        raise ParseError("no document on this page (blocked or layout changed?)")

    # It has two heading cells: the PDF link with its file size, then the title.
    heading_cells = content.select("td.tableheader")
    if len(heading_cells) < 2:
        raise ParseError("expected a PDF cell and a title cell")
    pdf_cell, title_cell = heading_cells[:2]
    title = TITLE_UPDATE_NOTE.sub("", " ".join(title_cell.get_text().split()))

    # Neither cell is part of the document itself, so remove both.
    pdf_cell.decompose()
    title_cell.decompose()
    text = html_to_text(content)

    # Header fields sit above the greeting. Below it, other circulars are cited.
    greeting = GREETING.search(text)
    if greeting is None:
        raise ParseError("no 'Madam / Sir' line, so the header has no clear end")
    header = text[: greeting.start()]

    reference = parse_reference(header)
    if reference is None:
        raise ParseError("no RBI reference number in the header")
    reference_no, identity_key = reference

    # The issue date is the first date after the reference number.
    issue_date = DATE.search(header, header.index(reference_no))
    if issue_date is None:
        raise ParseError("no issue date after the reference number")

    series = SERIES.search(header)
    updates = [to_date(found) for found in UPDATED_ON.findall(header)]

    return ParsedDocument(
        identity_key=identity_key,
        issuer=ISSUER,
        reference_no=reference_no,
        series_no=series.group() if series else None,
        title=title,
        issue_date=to_date(issue_date.group()),
        source_updated_on=max(updates, default=None),
        extracted_text=text,
        content_hash=hash_text(text),
    )


def main(folder: str) -> None:
    for path in sorted(Path(folder).glob("*.html")):
        doc = parse_document(path.read_bytes())
        print(f"{doc.identity_key:22} {doc.issue_date}  {doc.content_hash[:8]}  "
              f"{len(doc.extracted_text):>6} chars  {doc.title[:60]}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main(sys.argv[1])
