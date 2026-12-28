"""Parser tests on saved pages/PDFs (tests/pages/). No network."""
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import listings  # noqa: E402
import mpsc_api  # noqa: E402
import ssc_api  # noqa: E402
import upsc_rss  # noqa: E402

PAGES = ROOT / "tests" / "pages"


def test_kerala_table():
    page = (PAGES / "kerala_notifications.html").read_text(encoding="utf-8", errors="ignore")
    rows = listings.parse(page, "https://www.keralapsc.gov.in/notifications",
                          "Kerala PSC", "Kerala", mode="table")
    assert len(rows) >= 15
    rid, d = rows[0]
    assert rid.startswith("kerala-psc-")
    assert "EXTRA ORDINARY GAZETTE" in d["title"]
    assert d["category_or_ref"]
    assert d["last_date_raw"]


def test_bpsc_links():
    page = (PAGES / "bpsc_home.html").read_text(encoding="utf-8", errors="ignore")
    rows = listings.parse(page, "https://bpsc.bihar.gov.in/", "BPSC", "Bihar", mode="links")
    assert len(rows) >= 10
    pdfs = [d for _, d in rows if d["url"].lower().split("?")[0].endswith(".pdf")]
    assert len(pdfs) >= 10


def test_ssc_liveexams():
    text = (PAGES / "ssc_liveexams.json").read_text(encoding="utf-8")
    rows = ssc_api.parse(text)
    assert len(rows) >= 1
    rid, d = rows[0]
    assert rid
    assert d["board"] == "SSC"
    assert d["application_end"]


def test_upsc_rss_and_pdf():
    rss = (PAGES / "upsc_rss.xml").read_text(encoding="utf-8", errors="ignore")
    items = upsc_rss.parse_rss(rss)
    assert items and items[0]["pdf_url"].endswith(".pdf")
    txt = upsc_rss.pdf_text((PAGES / "upsc_adv15.pdf").read_bytes())
    assert len(txt) > 5000
    f = upsc_rss.extract_vacancies(txt)
    assert f["posts"], "no post rows extracted"
    assert f["vacancies_total"] == 8
    assert f["reservation"] and f["reservation"]["UR"] == 4
    assert f["closing_date"] == "2027-01-01"


def test_csbc_nested_tables_no_date_only_titles():
    # CSBC homepage nests the real Date|Subject table inside layout
    # tables. Regression: rows from the outer table produced
    # date-only junk records (22 of 247 before the fix).
    page = (PAGES / "csbc_home.html").read_text(encoding="utf-8", errors="ignore")
    rows = listings.parse(page, "https://csbc.bihar.gov.in/", "CSBC", "Bihar", mode="auto")
    assert len(rows) >= 200
    assert not [d for _, d in rows
                if re.fullmatch(r"\d{2}[-/]\d{2}[-/]\d{4}", d["title"].strip())]
    assert any("Advt. No." in d["title"] for _, d in rows)


def test_meghalaya_links():
    page = (PAGES / "meghalaya_home.html").read_text(encoding="utf-8", errors="ignore")
    rows = listings.parse(page, "https://mpsc.meghalaya.gov.in/",
                          "Meghalaya PSC", "Meghalaya", mode="links")
    assert len(rows) >= 500
    pdfs = [d for _, d in rows if d["url"].lower().split("?")[0].endswith(".pdf")]
    assert len(pdfs) >= 500


def test_rrb_like_description_beats_generic_title():
    # RRB category tables: generic Title column, real titles in
    # Description, no anchors in rows (same URL would collapse dedupe).
    page = """
    <table><tr><th>S.No.</th><th>CEN Number</th><th>Title</th>
    <th>Description</th><th>Publication Date</th><th>Action</th></tr>
    <tr><td>1</td><td>09/2026</td><td>Notification</td>
    <td>Corrigendum no.1 of CEN [09/2026]</td><td>09-11-2026</td><td>Select Language</td></tr>
    <tr><td>2</td><td>09/2026</td><td>Notification</td>
    <td>Detailed Centralized Employment Notification 09/2026</td><td>05-11-2026</td><td>Select Language</td></tr>
    </table>"""
    rows = listings.parse(page, "https://rrb.indianrailways.gov.in/getdata",
                          "RRB", "India", mode="table")
    assert len(rows) == 2
    assert any("Corrigendum" in d["title"] for _, d in rows)
    assert any("Detailed Centralized" in d["title"] for _, d in rows)
    assert all(d["category_or_ref"] == "09/2026" for _, d in rows)
    assert all(d["url"] == "https://rrb.indianrailways.gov.in/getdata" for _, d in rows)


def test_page_link_fallback_tiers():
    anchors_page = """
    <a href="/ViewDocument.aspx?CDID=abc">Provisional Merit List regarding engagement of candidates GPRB/1/2025</a>
    """
    rows = listings.parse(anchors_page, "https://example.gov.in/", "Example", "", mode="auto")
    assert any("ViewDocument" in d["url"] for _, d in rows)

    rows_page = """
    <table><tr><td>Notice regarding engagement for ongoing Digitization Project of the Court matters</td><td>01-01-2026</td><td><a href="/getfile/abc=">View</a></td></tr></table>
    """
    rows2 = listings.parse(rows_page, "https://example.gov.in/", "Example", "", mode="auto")
    assert any("Digitization" in d["title"] for _, d in rows2)


def test_mode_validation():
    with pytest.raises(ValueError):
        listings.parse("<p>x</p>", "https://example.gov.in/", "Example", "", mode="bogus")


def test_ssc_parse_robustness():
    assert ssc_api.parse("[]") == []
    assert ssc_api.parse('{"data": {"x": 1}}') == []
    rows = ssc_api.parse(
        '{"data": [{"id": 0, "examDescription": "Valid exam title here", '
        '"attachments": [123, {"url": "https://x/y.pdf"}]}]}')
    assert len(rows) == 1 and rows[0][0] == "0"
    assert rows[0][1]["attachments"] == ["https://x/y.pdf"]


def test_mpsc_decrypt_roundtrip_and_strictness():
    import base64

    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    plain = b'{"8": {"webContentList": [{"id": 1, "descInEnglish": "<b>Advt</b> Notice", "publicationDate": "2026-12-23"}]}}'
    pad = 16 - len(plain) % 16
    enc = Cipher(algorithms.AES(b"1234567812345678"),
                 modes.CBC(b"1234567812345678")).encryptor()
    ct = enc.update(plain + bytes([pad]) * pad) + enc.finalize()
    b64 = base64.b64encode(ct).decode()
    assert mpsc_api.decrypt_mpsc(b64) == plain.decode()
    rows = mpsc_api.parse_mpsc_json(mpsc_api.decrypt_mpsc(b64))
    assert rows and rows[0][1]["title"] == "Advt Notice"
    with pytest.raises(ValueError):
        mpsc_api.decrypt_mpsc(base64.b64encode(b"1234567890123456").decode())


def test_nested_cell_table_direct_cells():
    page = """
    <table><tr><th>Date</th><th>Subject</th></tr>
    <tr><td><table><tr><td>2026-01-01</td><td>INNERCELL</td></tr></table></td>
    <td>Real Notice Title Here For The Post</td></tr></table>"""
    rows = listings.parse(page, "https://example.gov.in/", "Example", "", mode="table")
    assert rows and rows[0][1]["title"] == "Real Notice Title Here For The Post"


def test_postback_record():
    page = """<a href="javascript:__doPostBack('ctl00$x','')">Detailed recruitment notice for the post of Assistant Professor</a>
    <a href="JavaScript:__doPostBack('ctl00$y','')">Second detailed recruitment notice title for another post</a>"""
    rows = listings.parse(page, "https://example.gov.in/", "Example", "", mode="auto")
    pb = [d for _, d in rows if d.get("source") == "postback"]
    assert len(pb) == 2
    assert all(d["url"] == "https://example.gov.in/" for d in pb)
    assert all(not d["url"].lower().startswith("javascript:") for _, d in rows)
