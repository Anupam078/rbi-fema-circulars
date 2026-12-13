"""Parser tests. They use real saved RBI pages, so they run offline."""

import csv
import re
from datetime import date
from pathlib import Path

import pytest

from app.parser import ParseError, parse_document, parse_reference

DATA = Path(__file__).parent.parent / "data"


def page(name: str) -> str:
    return (DATA / "raw" / f"{name}.html").read_text(encoding="utf-8")


# The odd formats found on real RBI pages
@pytest.mark.parametrize(
    "header, key",
    [
        ("RBI/2026-27/320 A.P. (DIR Series) Circular No. 30", "RBI:2026-27:320"),
        ("RBI/2026-27/325A.P. (DIR Series) Circular No. 31", "RBI:2026-27:325"),
        ("RBI/2026-2027/269 A.P. (DIR Series) Circular No. 22", "RBI:2026-27:269"),
        (
            "RBI/FED/2026-27/298 A.P. (DIR Series) Circular. No 28",
            "RBI:FED:2026-27:298",
        ),
    ],
)
def test_reference_formats_become_one_clean_key(header, key):
    assert parse_reference(header)[1] == key


def test_text_without_an_rbi_reference_gives_none():
    assert parse_reference("No. FEMA.396(5)/2026-RB") is None


# Every page must match the list we made by hand
with open(DATA / "candidates.csv", encoding="utf-8") as file:
    CANDIDATES = list(csv.DictReader(file))


@pytest.mark.parametrize("row", CANDIDATES, ids=lambda row: row["rbi_ref_as_printed"])
def test_every_page_matches_the_candidate_list(row):
    page_id = re.search(r"id=(\d+)", row["url"], re.IGNORECASE).group(1)
    kind = "master_direction" if "MasDirections" in row["url"] else "notification"
    doc = parse_document(page(f"{kind}_{page_id}"))
    assert doc.reference_no == row["rbi_ref_as_printed"]
    assert doc.series_no == row["series_no_as_printed"]
    assert doc.issue_date == date.fromisoformat(row["issue_date"])


def test_date_in_the_title_is_not_used_as_the_issue_date():
    doc = parse_document(page("notification_13770"))
    assert "April 30, 2025" in doc.title
    assert doc.issue_date == date(2026, 11, 30)


def test_master_direction_keeps_both_dates():
    doc = parse_document(page("master_direction_10485"))
    assert doc.issue_date == date(2016, 7, 5)
    assert doc.source_updated_on == date(2026, 12, 3)
    assert "Updated as on" not in doc.title


def test_footnote_marker_does_not_change_an_amount():
    text = parse_document(page("master_direction_10485")).extracted_text
    assert "USD 5 [4] million" in text
    assert "USD 54" not in text


# The hash must ignore the website and notice the law
def test_hash_ignores_changes_outside_the_document():
    html = page("notification_13773")
    changed = html.replace("294 kb", "301 kb").replace(
        "</body>", "<p>New footer</p></body>"
    )
    assert changed != html
    assert parse_document(changed).content_hash == parse_document(html).content_hash


def test_hash_changes_when_the_legal_text_changes():
    html = page("notification_13773")
    changed = html.replace("USD 2 million", "USD 3 million", 1)
    assert changed != html
    assert parse_document(changed).content_hash != parse_document(html).content_hash


def test_blocked_page_is_rejected():
    with pytest.raises(ParseError):
        parse_document("<html><body>The request is blocked.</body></html>")
