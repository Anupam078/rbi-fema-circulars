"""API tests. They need PostgreSQL, using the settings in .env."""

from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.api import app, get_connection
from app.load import save
from app.parser import ParsedDocument, hash_text

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)


def add(conn, serial: int, issue_date: date, text: str) -> None:
    doc = ParsedDocument(
        identity_key=f"RBI:2026-27:{serial}",
        issuer="Reserve Bank of India",
        reference_no=f"RBI/2026-27/{serial}",
        series_no=None,
        title=f"Circular {serial}",
        issue_date=issue_date,
        source_updated_on=None,
        extracted_text=text,
        content_hash=hash_text(text),
    )
    save(conn, doc, f"https://www.rbi.org.in/{serial}", NOW)


@pytest.fixture
def client(conn):
    add(conn, 1, date(2026, 9, 1), "Accounts of non-resident banks")
    add(conn, 2, date(2026, 10, 1), "Limits on outward remittances are removed")
    add(conn, 3, date(2026, 12, 1), "Reserve for remittance of foreign exchange")
    app.dependency_overrides[get_connection] = lambda: conn
    yield TestClient(app)
    app.dependency_overrides.clear()


def titles(response) -> list[str]:
    assert response.status_code == 200
    return [document["title"] for document in response.json()]


def test_no_filters_lists_everything_newest_first(client):
    response = client.get("/documents")
    assert titles(response) == ["Circular 3", "Circular 2", "Circular 1"]
    assert response.json()[0]["snippet"] is None


def test_keyword_matches_other_word_forms(client):
    response = client.get("/documents", params={"q": "remittance"})
    assert sorted(titles(response)) == ["Circular 2", "Circular 3"]
    assert all("**remittance" in document["snippet"] for document in response.json())


def test_date_filter_includes_both_ends(client):
    dates = {"from_date": "2026-09-01", "to_date": "2026-10-01"}
    assert titles(client.get("/documents", params=dates)) == [
        "Circular 2",
        "Circular 1",
    ]


def test_keyword_and_date_work_together(client):
    filters = {"q": "remittance", "from_date": "2026-11-01"}
    assert titles(client.get("/documents", params=filters)) == ["Circular 3"]


def test_search_ignores_replaced_text_but_history_keeps_it(client, conn):
    add(conn, 2, date(2026, 10, 1), "Limits on outward payments are removed")
    assert titles(client.get("/documents", params={"q": "remittance"})) == [
        "Circular 3"
    ]

    found = client.get("/documents", params={"q": "payments"}).json()[0]
    assert found["version_number"] == 2
    versions = client.get(f"/documents/{found['id']}").json()["versions"]
    assert [version["version_number"] for version in versions] == [2, 1]
    assert "remittances" in versions[1]["extracted_text"]


def test_no_match_is_an_empty_list(client):
    assert titles(client.get("/documents", params={"q": "cryptocurrency"})) == []


def test_sql_in_the_keyword_is_treated_as_plain_text(client):
    attack = "'; DROP TABLE documents; --"
    assert client.get("/documents", params={"q": attack}).status_code == 200
    assert len(titles(client.get("/documents"))) == 3


@pytest.mark.parametrize(
    "params",
    [
        {"from_date": "not-a-date"},
        {"from_date": "2026-12-01", "to_date": "2026-01-01"},
        {"limit": 0},
        {"q": "\x00"},
    ],
)
def test_bad_input_is_rejected(client, params):
    assert client.get("/documents", params=params).status_code == 422


def test_unknown_document_is_404(client):
    assert client.get("/documents/999999").status_code == 404


def test_home_opens_the_api_page(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/docs"
