"""Loader tests. They need PostgreSQL, using the settings in .env."""

from dataclasses import replace
from datetime import date, datetime, timezone

import psycopg
import pytest

from app.load import save
from app.parser import ParsedDocument, hash_text

MONDAY = datetime(2026, 12, 7, tzinfo=timezone.utc)
TUESDAY = datetime(2026, 12, 8, tzinfo=timezone.utc)
URL = "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=1&Mode=0"

DOC = ParsedDocument(
    identity_key="RBI:2026-27:320",
    issuer="Reserve Bank of India",
    reference_no="RBI/2026-27/320",
    series_no="A.P. (DIR Series) Circular No. 30",
    title="FERR Amendment",
    issue_date=date(2026, 12, 3),
    source_updated_on=None,
    extracted_text="The threshold is USD 2 million.",
    content_hash=hash_text("The threshold is USD 2 million."),
)


def with_text(doc: ParsedDocument, text: str) -> ParsedDocument:
    return replace(doc, extracted_text=text, content_hash=hash_text(text))


def counts(conn) -> tuple[int, int]:
    return conn.execute(
        "SELECT (SELECT count(*) FROM documents),"
        "       (SELECT count(*) FROM document_versions)"
    ).fetchone()


def test_rerun_adds_no_rows(conn):
    assert save(conn, DOC, URL, MONDAY) == "new"
    assert save(conn, DOC, URL, MONDAY) == "unchanged"
    assert counts(conn) == (1, 1)


def test_changed_text_adds_a_version_and_keeps_the_old_one(conn):
    save(conn, DOC, URL, MONDAY)
    changed = with_text(DOC, "The threshold is USD 3 million.")
    assert save(conn, changed, URL, TUESDAY) == "changed"
    assert counts(conn) == (1, 2)
    assert conn.execute(
        "SELECT version_number, extracted_text, fetched_at"
        " FROM document_versions ORDER BY version_number"
    ).fetchall() == [
        (1, "The threshold is USD 2 million.", MONDAY),
        (2, "The threshold is USD 3 million.", TUESDAY),
    ]


def test_same_document_at_another_url_is_not_a_new_document(conn):
    save(conn, DOC, URL, MONDAY)
    assert save(conn, DOC, URL + "&copy=1", MONDAY) == "unchanged"
    assert counts(conn) == (1, 1)


def test_new_circular_adds_one_row_to_each_table(conn):
    save(conn, DOC, URL, MONDAY)
    assert (
        save(conn, replace(DOC, identity_key="RBI:2026-27:330"), URL, MONDAY) == "new"
    )
    assert counts(conn) == (2, 2)


def test_last_checked_only_moves_forward(conn):
    save(conn, DOC, URL, MONDAY)
    save(conn, DOC, URL, TUESDAY)
    save(conn, DOC, URL, MONDAY)  # reloading an older file
    assert conn.execute(
        "SELECT first_seen_at, last_checked_at FROM documents"
    ).fetchone() == (MONDAY, TUESDAY)


def test_a_failed_save_leaves_nothing_behind(conn):
    broken = replace(DOC, extracted_text=None)
    with pytest.raises(psycopg.errors.NotNullViolation):
        save(conn, broken, URL, MONDAY)
    assert counts(conn) == (0, 0)
