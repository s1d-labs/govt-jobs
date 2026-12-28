"""Task `ssc_api`: SSC live examinations JSON (ssc.gov.in).

Try without the hub: python ssc_api.py --local [api_url]
Pure parse(): tested on a saved response in tests/.
"""
import gzip
import json
import os
import sys
import time

import requests
from scrape_hub_client import HubClient, LocalHub, timed_get

try:
    from scrape_hub_client import ca_bundle
except Exception:  # pragma: no cover
    ca_bundle = None

PROJECT = os.environ.get("SCRAPE_POOL_PROJECT", "")
DEADLINE = time.time() + float(os.environ.get("SCRAPE_MAX_HOURS", "1")) * 3600 - 120
UA = "s1d-labs scraper (https://github.com/s1d-labs) - govt-jobs family"
API = "https://ssc.gov.in/api/admin/5.1/liveExams"


def _date(v):
    return str(v)[:10] if v else None


def parse(text):
    """[(record_id, data)] for one liveExams response. Pure."""
    doc = json.loads(text)
    if not isinstance(doc, dict):
        return []
    data = doc.get("data")
    if not isinstance(data, list):
        return []
    out = []
    for d in data:
        if not isinstance(d, dict):
            continue
        rid_raw = next((d.get(k) for k in ("id", "examId", "displayExamCode")
                        if d.get(k) not in (None, "")), None)
        if rid_raw is None:
            continue
        title = d.get("examDescription") or d.get("examName") or ""
        if not isinstance(title, str) or len(title.strip()) < 4:
            continue
        atts = d.get("attachments")
        att_urls = []
        if isinstance(atts, list):
            for a in atts:
                if isinstance(a, str) and a:
                    att_urls.append(a)
                elif isinstance(a, dict):
                    u = a.get("url") or a.get("fileUrl")
                    if isinstance(u, str) and u:
                        att_urls.append(u)
        out.append((str(rid_raw), {
            "board": "SSC", "state": "India (central)",
            "title": title,
            "exam_code": d.get("displayExamCode") or d.get("examCode"),
            "exam_year": d.get("examYear"),
            "application_start": _date(d.get("applicationStartDate")),
            "application_end": _date(d.get("applicationEndDate")),
            "exam_date": _date(d.get("examDate")),
            "fee": d.get("fee"), "min_age": d.get("minAge"), "max_age": d.get("maxAge"),
            "attachments": att_urls[:5],
            "source": "liveExams API",
        }))
    return out


def fetch(hub, session, url):
    r = timed_get(hub, session, url, timeout=30,
                  headers={"User-Agent": UA, "Accept": "application/json",
                           "Referer": "https://ssc.gov.in/"})
    if r is None or r.status_code != 200:
        return None
    return r.text


def local(url=API):
    hub = LocalHub()
    s = requests.Session()
    if ca_bundle:
        try:
            s.verify = ca_bundle()
        except Exception:
            pass
    text = fetch(hub, s, url)
    rows = parse(text) if text else []
    try:
        for rid, data in rows:
            print(json.dumps({"record_id": rid, "data": data}, ensure_ascii=False))
    except BrokenPipeError:
        return
    print(f"{len(rows)} records, counters {hub.counts}", file=sys.stderr)


def main():
    hub = HubClient(PROJECT, job_index=int(os.environ.get("SCRAPE_JOB_INDEX", "0")),
                    total_jobs=int(os.environ.get("SCRAPE_TOTAL_JOBS", "1")))
    s = requests.Session()
    if ca_bundle:
        try:
            s.verify = ca_bundle()
        except Exception:
            pass
    try:
        while time.time() < DEADLINE:
            if hub.settings.get("paused"):
                time.sleep(30)
                continue
            items = hub.claim(1, steal=True, retry_failed=True)
            if not items:
                break
            item = items[0]
            text = fetch(hub, s, item["payload"].get("api_url", API))
            if text is None:
                hub.complete([item["key"]], "failed", error="api did not load")
                continue
            hub.upload_many([(f"pages/{item['key']}.json.gz",
                              gzip.compress(text.encode()), "application/gzip")])
            try:
                rows = parse(text)
            except Exception as e:
                hub.complete([item["key"]], "failed",
                             error=f"parse: {type(e).__name__}: {e}"[:200])
                continue
            if not rows and item["payload"].get("expected", 0) >= 10:
                hub.complete([item["key"]], "failed",
                             error=f"0 rows (expected {item['payload']['expected']})")
                continue
            for rid, data in rows:
                hub.record(rid, {**data, "page": item["key"]})
            hub.complete([item["key"]], "done", fetched=len(rows))
            time.sleep(max(0.5, hub.settings.get("delay_ms", 0) / 1000))
        hub.close()
    except BaseException as e:
        hub.close("failed", f"{type(e).__name__}: {e}"[:200])
        raise


if __name__ == "__main__":
    if sys.argv[1:2] == ["--local"]:
        local(sys.argv[2] if len(sys.argv) > 2 else API)
    else:
        main()
