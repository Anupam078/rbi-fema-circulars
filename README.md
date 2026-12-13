# FEMA Document Manager

Collects 13 Reserve Bank of India (RBI) documents on foreign exchange (FEMA),
stores them in PostgreSQL with a full version history, and serves them through a
small search API. Running the ingestion again never creates copies.

## The brief, point by point

| The task asked for | How this project does it | Where |
|---|---|---|
| 10 to 20 circulars or notifications from an official source (RBI or SEBI, on cross-border remittances or FEMA) | 13 RBI documents on FEMA, downloaded from rbi.org.in: circulars No. 20 to 31 of 2026-27 and one Master Direction | `app/fetch.py`, `data/candidates.csv` |
| Store them in PostgreSQL | Two tables: `documents` and `document_versions` | `sql/schema.sql` |
| Metadata: source URL | `documents.source_url` | `sql/schema.sql` |
| Metadata: issue date | `documents.issue_date`, read from the circular's header | `app/parser.py` |
| Metadata: issuer | `documents.issuer` (Reserve Bank of India) | `app/parser.py` |
| Metadata: version | `document_versions.version_number`, with the text's hash and download time | `app/load.py` |
| Handle duplicates and re-runs without creating copies | One row per RBI reference number. A new version only when the text changes. `UNIQUE` constraints in the database. A second run reports `13 unchanged`. | `app/load.py`, [Re-runs add nothing](#re-runs-add-nothing) |
| A small API to search by keyword | `GET /documents?q=remittance` | `app/api.py` |
| Filter by date | `GET /documents?from_date=2026-10-01&to_date=2026-12-31` | `app/api.py` |
| A short README: design choices and what's next | [Design choices](#design-choices) and [What I'd do next](#what-id-do-next) below | this file |

## Run it

Needs Python 3.10+ and PostgreSQL (tested on Python 3.13 and PostgreSQL 18).

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

createdb fema_docs               # or create the database in pgAdmin
cp .env.example .env             # then put your PostgreSQL password in .env

python -m app.db                 # create the tables
python -m app.load               # load the 13 saved pages
python -m uvicorn app.api:app    # then open http://127.0.0.1:8000/docs
```

The downloaded pages are already in `data/raw`, so this doesn't contact RBI.
`python -m app.fetch --refresh` downloads them again. `pytest` runs the tests.
The database tests use a temporary schema that is rolled back, so your data is
not touched.

## Re-runs add nothing

```text
$ python -m app.load
13 new
Database now has 13 documents and 13 versions.

$ python -m app.load
13 unchanged
Database now has 13 documents and 13 versions.
```

## The documents

All of RBI's FEMA circulars to banks from No. 20 to No. 31 of 2026-27
(A.P. (DIR Series), September to December 2026), plus the Master Direction on
Risk Management and Inter-Bank Dealings that several of them refer to. The list
and source URLs are in `data/candidates.csv`.

I chose a continuous run of circular numbers instead of picking by keyword, so
you can check that the set has no gaps. It also covers the cases that matter:

- **an amendment chain:** No. 30 amends No. 26
- **a document updated in place:** the Master Direction says "Updated as on
  December 03, 2026" and keeps the same URL

## How I read "duplicate" and "version"

- **Duplicate:** the same legal instrument, identified by RBI's own reference
  number. Fetching it again, or finding it at another URL, updates nothing.
- **Version:** a change in the document's text. New text adds a version and the
  old one is kept. A change to the web page around the text is not a version.
  A circular that amends another is a separate document with its own number, not
  a version of the one it amends.

## Design choices

**Two tables.** `documents` holds what an instrument is: reference number,
issuer, issue date and source URL. `document_versions` holds what it said and
when we downloaded it. One table would force a choice between overwriting old
text, which destroys evidence, and copying the metadata into every version.

**Identity comes from RBI's reference number, normalised.** On real pages the
number appears as `RBI/2026-27/320`, `RBI/2026-2027/269` and
`RBI/FED/2026-27/298`. These become keys like `RBI:2026-27:269`. I didn't use
the circular's series number ("No. 30") because it restarts every financial
year, so two different circulars can share it.

**A version is detected by hashing the cleaned text, not the HTML.** I
downloaded No. 30 twice. The raw HTML differed (a security token and a label),
but the text hash was identical. Hashing the HTML would have added a false
version on every run.

**The database enforces uniqueness, not only Python.** `UNIQUE` constraints on
the identity key and on `(document, text hash)`, with `INSERT ... ON CONFLICT`.
Each document is saved in one transaction that locks its row. In a test with
four loaders writing at once, there were no duplicate or skipped version
numbers.

**Fetching and loading are separate.** RBI blocked me during research for
sending requests too quickly. `app.fetch` waits 6 seconds between pages, stops
if blocked, and records each page's URL and download time in
`data/raw/manifest.csv`. `app.load` reads only saved files, so it can be re-run
as often as needed.

**The parser fails loudly.** If a required field is missing, as on a "request
blocked" page, the document is reported and skipped rather than stored with a
guess. One real problem it handles: the Master Direction prints
"USD 5<sup>4</sup> million", where 4 is a footnote number. Simple text
extraction stores "USD 54 million". The parser stores `USD 5 [4] million`.

**Search uses only the latest version of each document,** so replaced text never
appears as current. It uses PostgreSQL full-text search with a GIN index:
`remittance` also matches "remittances", and phrases work in quotes. User input
is always passed as a query parameter, never pasted into the SQL.

## API

| Endpoint | Purpose |
|---|---|
| `GET /documents?q=&from_date=&to_date=&limit=` | Search the current text. All filters are optional. Keyword results are ranked and include a matching snippet. |
| `GET /documents/{id}` | One document with the full text of every stored version, newest first |

Example: `/documents?q="foreign exchange risk reserve"&from_date=2026-10-01`

## Known limits

- If text changes from A to B and back to A, the return to A is not recorded,
  because the A hash already exists for that document.
- The date filter uses the original issue date, so a 2026 filter does not show
  the Master Direction (issued 2016, updated December 2026). Its
  `source_updated_on` field shows the update date.
- Version 1 is the first text this system downloaded, not RBI's original text.
- The document list is fixed. New circulars are not discovered automatically.
- Only the HTML page is parsed. The PDF and any linked annexes are not.
- Title and other document fields are recorded when a document is first seen.
  A later correction shows up only in the text versions.

## What I'd do next

1. **"As of" search.** Return the text exactly as stored on a given date, for
   example `?as_of=2026-11-01`. A deal team could then see what a rule said on
   the day they gave advice. The `fetched_at` timestamps already support this.
2. **Links between documents.** Extract the circulars each document refers to
   (No. 30 refers to No. 26) into a table. I'd label them "refers to", not
   "amends", until the difference can be checked, because a wrong "amends" link
   is worse than none.
3. **Question answering with citations (RAG).** Split each current version into
   chunks along its numbered paragraphs. Add vector search with pgvector next to
   the existing keyword search, so exact terms like "FERR" still match. Every
   answer cites the circular, its reference number and its version, and says
   "not found in the sources" instead of guessing. I'd measure faithfulness and
   whether each citation supports its claim before trusting it, because in legal
   work a wrong answer with a citation is worse than no answer.
4. **Automatic updates.** Check RBI's listing on a schedule, add new circulars,
   and re-fetch existing ones to detect changes.
5. **A second issuer.** Add SEBI. The identity key already starts with the
   issuer.
6. **Production basics.** Connection pooling, authentication and CI.

## Project layout

```text
app/fetch.py    download pages politely, record URL and time
app/parser.py   HTML to fields, cleaned text and hash
app/load.py     save to PostgreSQL without duplicates
app/api.py      search API
app/db.py       connection and table setup
sql/schema.sql  tables, constraints and indexes
data/           document list and saved pages
tests/          parser, loader and API tests
```
