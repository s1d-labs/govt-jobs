"""The `sites` task's loop, with a stand-in for the network."""
import io
import json
import sys
from pathlib import Path

import pytest
from scrape_hub_client import LocalHub

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sites  # noqa: E402

LIST = '<a href="/a.html">Recruitment of drivers</a><a href="/b.html">Vacancy notice for nurses</a><a href="/c.html">Walk-in for clerks</a>'
NOTICE = ("<p>Applications are invited from eligible candidates for 3 posts of Driver. Qualification: 10th. Age limit 35 years. "
          "Remuneration Rs. 20,000 per month. Last date 10/01/2027. Send the application form to the office of the Director.</p>").encode()


def run(monkeypatch, answers, **payload):
    def get(self, url, cap, form=None):
        a = answers.get(url.rsplit("/", 1)[-1])
        if a is None:
            raise sites.NoAnswer("HTTP 404")
        return url, a, "text/html"
    monkeypatch.setattr(sites.Site, "get", get)
    out = io.StringIO()
    item = {"key": "k", "attempts": payload.pop("attempts", 1), "payload": {"host": "x.gov.in", "name": "X", "state": "Goa", "pages": ["https://x.gov.in/list"], **payload}}
    hub = LocalHub(items=[item], out=out)
    sites.work(hub)
    return hub, [json.loads(line) for line in out.getvalue().splitlines()]


def test_notices_become_records(monkeypatch):
    hub, recs = run(monkeypatch, {"list": LIST.encode(), "a.html": NOTICE, "b.html": b"<p>short</p>"})
    by = {r["data"]["url"][-6:]: r["data"] for r in recs}
    assert hub.done == ["k"] and len(recs) == 3
    assert by["a.html"]["kind"] == "advert" and by["a.html"]["posts"] == 3 and by["a.html"]["last_date"] == "2027-01-10"
    assert by["b.html"]["kind"] == "unreadable" and "posts" not in by["b.html"]
    assert by["c.html"]["kind"] == "not opened" and by["c.html"]["reason"] == "HTTP 404"


def test_parts_share_the_links(monkeypatch):
    seen = []
    for n in range(3):
        _, recs = run(monkeypatch, {"list": LIST.encode(), "a.html": NOTICE, "b.html": NOTICE, "c.html": NOTICE}, part=n, parts=3)
        seen += [r["record_id"] for r in recs]
    assert len(seen) == len(set(seen)) == 3


@pytest.mark.parametrize("attempts,status", [(1, "failed"), (3, "done")])
def test_a_dead_site_is_retried_then_listed(monkeypatch, attempts, status):
    hub, recs = run(monkeypatch, {}, attempts=attempts)
    assert not recs and (hub.failed if status == "failed" else hub.done) == ["k"]


def test_employment_news_issues_become_records(monkeypatch):
    api = json.dumps({"papers": {"data": [{"id": 1245, "title": "Issue no 37, 12 - 18 December 2026", "date": "2026-12-12", "readable": True}]}}).encode()
    monkeypatch.setattr(sites.Site, "get", lambda self, url, cap, form=None: (url, api, "application/json"))
    out = io.StringIO()
    item = {"key": "k", "attempts": 1, "payload": {"host": "employmentnews.gov.in", "name": "Employment News", "api": "employment_news", "pages": []}}
    hub = LocalHub(items=[item], out=out)
    sites.work(hub)
    recs = [json.loads(line) for line in out.getvalue().splitlines()]
    assert hub.done == ["k"] and recs[0]["record_id"] == "employmentnews.gov.in-issue-1245" and recs[0]["data"]["kind"] == "journal issue"
