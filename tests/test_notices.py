"""The `sites` task's pure functions, on saved pages and on wording from real notices. No network."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import family  # noqa: E402
import notices  # noqa: E402

PAGES = ROOT / "tests" / "pages"


def links(name, base):
    return notices.job_links(notices.decode((PAGES / name).read_bytes()), base)


def test_links_on_the_shared_government_template():
    got = links("s3waas_coimbatore.html", "https://coimbatore.nic.in/notice_category/recruitment/")
    assert got and all(x["url"].startswith("http") for x in got)
    assert any(x["url"].endswith(".pdf") and notices.JOB.search(x["title"]) for x in got)
    assert len({x["url"] for x in got}) == len(got)


def test_links_in_a_list_loaded_by_script():
    got = links("mppsc_list.html", "https://mppsc.mp.gov.in/Advertisement")
    assert sum("Advertisement for" in x["title"] for x in got) >= 5


def test_link_rules():
    page = """<a href="/recruitment">Recruitment</a><a href="#">Vacancy for clerks</a><a href="/r.pdf">Result of recruitment test</a>
      <table><tr><td>3</td><td>Walk-in interview for Staff Nurse</td><td><a href="/f/77.pdf">View</a></td></tr></table>
      <a href="/files/Advt_12_2026.pdf">Click here</a><a href="javascript:x()">Recruitment of drivers</a>"""
    got = {x["url"]: x["title"] for x in notices.job_links(page, "https://x.gov.in/a")}
    assert set(got) == {"https://x.gov.in/f/77.pdf", "https://x.gov.in/files/Advt_12_2026.pdf"}
    assert "Staff Nurse" in got["https://x.gov.in/f/77.pdf"]


def test_layout_table_is_not_a_row():
    page = "<table><tr><td>" + "Results of the examination. " * 80 + '<a href="/a.pdf">Recruitment of 5 drivers</a></td></tr></table>'
    assert [x["title"] for x in notices.job_links(page, "https://x.gov.in/")] == ["Recruitment of 5 drivers"]


def test_decode_ignores_a_wrong_charset():
    page = '<html><head><meta charset="windows-1252"></head><body>भर्ती विज्ञापन</body></html>'.encode()
    assert "भर्ती विज्ञापन" in notices.decode(page)
    assert notices.decode("naïve".encode("latin-1"), "text/html; charset=iso-8859-1") == "naïve"


ADVERT = ("Walk-in interview. Applications are invited from eligible candidates for the post of Project Associate. Qualification: M.Sc. "
          "Age limit 35 years. Remuneration Rs. 31,000 per month. Last date 10/01/2027.")


def test_judge():
    assert notices.judge(ADVERT)[0] == "advert"
    assert notices.judge("Result. List of selected candidates for the post of Clerk. Qualification and salary as in the vacancy circular. Last date to join: " + "Roll no. 12. " * 20)[0] == "other"
    assert notices.judge(ADVERT, "Corrigendum to Advt 3")[0] == "other"
    assert notices.judge(ADVERT, "Staff Nurse Recruitment - List of Selected Candidates")[0] == "other"
    assert notices.judge(ADVERT, "Download Call Letter for Online Written Examination")[0] == "other"
    assert notices.judge("scan")[0] == "unreadable"
    deputation = "Applications are invited for the posts on deputation basis. The vacancy circular says how to apply. " * 3
    assert notices.judge(deputation, "Vacancy circular for filling up the posts on deputation")[0] == "advert"
    assert notices.judge(deputation, "Interview dates for the post of Clerk")[0] == "other"
    assert notices.judge("The institute was founded in 1950 and teaches many subjects to students of the region. " * 3)[0] == "other"


def test_old_hindi_font_is_read_as_an_image():
    krutidev = "fcgkj ljdkj x`g foHkkx vkj{kh 'kk[kk dsUnzh; p;u i\"kZn flikgh HkrhZ fcgkj osclkbV egRoiw.kZ lwpuk lanHkZ foKkiu la[;k " * 4
    assert notices.garbled(krutidev)
    assert not notices.garbled(ADVERT * 2)


@pytest.mark.parametrize("title,text,n", [
    ("", "Total Vacancies: 18 3. Monthly Stipend", 18),
    ("", "engagement against five (05) positions of Young Professionals", 5),
    ("", "No. of Vacancy 01 Mode of Engagement", 1),
    ("", "2. NUMBER OF POST :01 3. ELIGIBILITY", 1),
    ("Filling up of 02 (two) posts of Section Officer", "", 2),
    ("", "25,487 vacancies for Constable", 25487),
    ("", "RECRUITMENT OF 450 VACANCIES OF CLERK IN PSPCL", 450),
    ("Filling 5 posts of Nurse Filling 5 posts of Nurse 22/12/2026", "", 5),
    ("", "Number of vacancies GDMO-03 posts", 3),
    ("", "Name of post Engineer Vacancy 02 Nos. Qualification B.E.", 2),
    ("", "Applications are invited for the post of Project Assistant on a project basis. Qualification: M.Sc.", 1),
    ("", "2. पद की संख्या: 10 3. आयु सीमा", 10),
    ("", "Vacancy: 4 (Four) posts", 4),
    ("", "लेखापाल के स्वीकृत ०४ पद हेतु आवेदन", 4),
])
def test_posts_stated(title, text, n):
    got = notices.posts(title, text)
    assert got["posts"] == n and got["posts_quote"]


@pytest.mark.parametrize("title,text", [
    ("", "Can I apply for more than one position? Yes"),
    ("", "in the ratio of 1:6 (one vacancy: six candidates)"),
    ("", "01 post will be filled with a suitable PwBD candidate"),
    ("1 Vacancy circular for the post of Controller of Publications", ""),
    ("1 Post-Doctoral Research Fellow Chemical Sciences", ""),
    ("", "Clerk / Stenographer / Peon Number of Posts 01 each Age Limit"),
    ("", "Applications are invited for the post of Assistant. There are several posts in the unit."),
    ("", "filling up of Group-A and Group-13 posts in Department of Space"),
    ("", "Sl. No. Subject No. of Posts 1 Physics 4 2 Chemistry 3"),
    ("Posts under Advt 2026-27 posts", "one post of Clerk and one post of Peon"),
    ("", "No. of posts: 3 ... No. of posts: 5"),
    ("", "in the ratio of 1:10 (for example, for 8 vacancies, maximum number of 80 candidates will be called)"),
    ("", "shortlisting, if there are 2 posts, then maximum of 20 candidates will be called"),
    ("", "Inviting applications for a RA-3 position for a sponsored project"),
    ("", "Works Department 4 0 0 Page 1 of 11 Posts Code"),
    ("2 Filling up of 1(one) post of Director and 1(one) post of Deputy Director", ""),
])
def test_posts_not_invented(title, text):
    assert notices.posts(title, text)["posts"] is None


def test_dates_and_number():
    f = notices.facts("Advt. No. IIITS/08/2026 Walk-in interview", "to be held on 9th December, 2026. The last date for receipt is 24-12-2026.")
    assert (f["advert_no"], f["last_date"], f["walk_in_date"]) == ("IIITS/08/2026", "2026-12-24", "2026-12-09")
    f = notices.facts("Staff Nurse recruitment 22/12/2026 31/12/2026 View (245 KB)", "")
    assert (f["listed_from"], f["listed_until"], f["last_date"]) == ("2026-12-22", "2026-12-31", None)
    assert notices.dates("31/02/2026 and 45.13.2026") == []
    f = notices.facts("Advt", "Dated 05-12-2026. Interview on 20.12.2026. Last day for submission is 15 January 2027.", with_posts=False)
    assert (f["notice_date"], f["last_date"]) == ("2026-12-05", "2027-01-15")
    f = notices.facts("Advt", "Dated: 05.12.2026. Last date: 28.02.2020", with_posts=False)
    assert f["last_date"] is None and f["last_date_raw"] == "2020-02-28"


def test_sources_and_queue():
    sites = json.loads((ROOT / "sources.json").read_text())
    hosts = [s["host"] for s in sites]
    assert len(hosts) == len(set(hosts)) > 1200
    assert all(s["pages"] and s["links"] > 0 for s in sites)
    items = family.site_items(None) + family.site_items(None, proxy=True) + family.site_items(None, js=True)
    keys = [i["key"] for i in items]
    assert len(keys) == len(set(keys)) and max(map(len, keys)) <= 200
    assert {i["payload"]["host"] for i in items} == set(hosts)
    first = family.site_items(family.FIRST_BATCH) + family.site_items(family.FIRST_BATCH, proxy=True) + family.site_items(family.FIRST_BATCH, js=True)
    assert {i["payload"]["host"] for i in first} == set(family.FIRST_BATCH)
    assert all(len(b) == 10 for b in family.BATCHES) and len({h for b in family.BATCHES for h in b}) == family.ACTIVE * 10


def test_scripts_and_notice_date():
    assert notices.scripts("Recruitment भर्ती विज्ञापन सूचना notice")["Devanagari"] > 0.3
    assert notices.notice_date("Advt 22/12/2026 31/12/2026", "", {"listed_from": "2026-12-22"}) == ("2026-12-22", "listing")
    assert notices.notice_date("Advt", "Dated: 05.12.2026 Subject", {}) == ("2026-12-05", "text")
    assert notices.notice_date("Advt", "no date", {}) == (None, None)


def test_link_style():
    page = '<table><tr><td>Walk-in interview for Nurse</td><td><a href="/a.pdf">View</a></td></tr></table><a href="/b.pdf">Advt 3 recruitment of clerks</a>'
    st = {x["url"][-5:]: x["style"] for x in notices.job_links(page, "https://x.gov.in/")}
    assert st == {"a.pdf": "table row", "b.pdf": "link"}


def test_dates_skip_interview_age_and_edit_window():
    f = notices.facts("Advt", "Notice dated 03.12.2026. Walk-in interview on 20.12.2026. Age as on 01.01.2027. Edit window up to 29.12.2026. "
                      "Last date for receipt of applications is 18 December 2026.", with_posts=False)
    assert (f["notice_date"], f["last_date"]) == ("2026-12-03", "2026-12-18")
    f = notices.facts("Advt", "Pay as per DOPT OM of 17.06.2010. Applications up to 10.01.2027", with_posts=False)
    assert f["notice_date"] is None


def test_more_other_kinds():
    t = "Applications are invited for the posts. How to apply is given below. Qualification: M.Sc. Age limit 35 years. Pay level 6. " * 2
    for title in ("Extension of last date for the post of Clerk", "Trade test schedule for the posts", "Application form for the post of Nurse"):
        assert notices.judge(t, title)[0] == "other", title
    assert notices.judge(t, "Advertisement for the post of Nurse")[0] == "advert"


def test_blank_form_links_and_more_kinds():
    page = '<a href="/a/Advt_12.pdf">Recruitment of Clerk</a><a href="/a/Application%20Form.pdf">Recruitment of Clerk application</a>'
    assert [x["url"][-11:] for x in notices.job_links(page, "https://x.gov.in/")] == ["Advt_12.pdf"]
    t = "Applications are invited online. Indian Air Force invites online application. How to apply is given below. " * 3
    assert notices.judge(t, "Indian Air Force invites online application for Agniveervayu intake 01/2026")[0] == "advert"
    for title in ("Temporary appointment order for the post of Clerk", "NCISM NEET Advertisement(English)", "पदभरती सुधारित वेळापत्रक"):
        assert notices.judge(t, title)[0] == "other", title


def test_date_separators_and_digits():
    assert [d.isoformat() for _, d in notices.dates("நாள் - 23:12.2026")] == ["2026-12-23"]
    assert [d.isoformat() for _, d in notices.dates("दिनांक ०५.१२.२०२६")] == ["2026-12-05"]
