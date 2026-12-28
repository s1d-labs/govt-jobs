"""Task `upsc_rss`: UPSC advertisements — RSS feed, then PDF text.

The PDF is the source of truth for numbers: vacancy counts per post,
reservation split, closing date. Text extraction uses pdftotext when
available; records still carry the listing fields when it is not.

Try without the hub: python upsc_rss.py --local [rss_url]
Pure parse_rss()/extract_vacancies(): tested on saved fixtures in tests/.
"""
import gzip
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

import requests
from scrape_hub_client import HubClient, LocalHub, timed_get

try:
    from scrape_hub_client import ca_bundle
except Exception:  # pragma: no cover
    ca_bundle = None

PROJECT = os.environ.get("SCRAPE_POOL_PROJECT", "")
DEADLINE = time.time() + float(os.environ.get("SCRAPE_MAX_HOURS", "1")) * 3600 - 120
# upsc.gov.in returns 403 to non-browser user agents from datacenter IPs
# (verified 22 Dec 2026); a browser UA is required from this network.
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0 Safari/537.36"
RSS = "https://www.upsc.gov.in/rss-feed/"

NUMWORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
            "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
            "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
            "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
            "twenty": 20}


def parse_rss(text):
    """[{adv_no, title, pdf_url, pub_date}] from the RSS feed. Pure."""
    root = ET.fromstring(text)
    out = []
    for item in root.iter("item"):
        def t(tag):
            el = item.find(tag)
            return (el.text or "").strip() if el is not None and el.text else ""
        link = t("link")
        if not link:
            continue
        out.append({"adv_no": t("guid") or t("description") or t("title"),
                    "title": t("description") or t("title"),
                    "pdf_url": link, "pub_date": t("pubDate")})
    return out


def extract_vacancies(text):
    """Best-effort structured facts from one advertisement PDF text. Pure."""
    flat = re.sub(r"\s+", " ", text or "")
    adv = re.search(r"ADVERTISEMENT NO\.?\s*([0-9]+/[0-9]+)", flat, re.I)
    posts, seen_post = [], set()
    pat = re.compile(r"(?:\(Vacancy No\.?\s*([0-9]+)\)\s*)?(\d+|[A-Za-z]+)\s+vacanc(?:y|ies)\s+for the post of\s+([^.]{8,140})", re.I)
    for m in pat.finditer(flat):
        raw = m.group(2).lower()
        n = int(raw) if raw.isdigit() else NUMWORDS.get(raw)
        if n is None:
            continue
        post = m.group(3).strip()[:160]
        key = (m.group(1), post, n)
        if key in seen_post:
            continue
        seen_post.add(key)
        posts.append({"vacancy_no": m.group(1), "post": post, "vacancies": n})
    reservation = {}
    for cat in ("UR", "EWS", "OBC", "SC", "ST"):
        mm = re.search(rf"\b{cat}-(\d+)\b", flat[:4000])
        if mm:
            reservation[cat] = int(mm.group(1))
    if len(reservation) < 2:
        reservation = None
    closing = None
    cm = re.search(r"CLOSING DATE.{0,160}?(\d{2})-(\d{2})-(\d{4})", flat, re.I | re.S)
    if cm:
        closing = f"{cm.group(3)}-{cm.group(2)}-{cm.group(1)}"
    else:
        idx = flat.upper().find("CLOSING DATE")
        seg = flat[idx:idx + 300] if idx >= 0 else flat[:2000]
        months = {m: i + 1 for i, m in enumerate(
            ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY",
             "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"])}
        mm2 = re.search(r"(\d{1,2})(?:ST|ND|RD|TH)?\s+([A-Z]+)\s*,?\s+(\d{4})", seg, re.I)
        if mm2 and mm2.group(2).upper() in months:
            closing = f"{mm2.group(3)}-{months[mm2.group(2).upper()]:02d}-{int(mm2.group(1)):02d}"
    return {"adv_no": adv.group(1) if adv else None, "posts": posts,
            "vacancies_total": sum(p["vacancies"] for p in posts) or None,
            "reservation": reservation, "closing_date": closing}


def pdf_text(data):
    """pdftotext -layout via stdin; empty string when unavailable."""
    try:
        p = subprocess.run(["pdftotext", "-layout", "-", "-"], input=data,
                           capture_output=True, timeout=90)
        return p.stdout.decode("utf-8", "ignore") if p.returncode == 0 else ""
    except Exception:
        return ""


def fetch(hub, session, url, binary=False):
    r = timed_get(hub, session, url, timeout=60, headers={"User-Agent": UA})
    if r is None or r.status_code != 200:
        return None
    if binary:
        return r.content
    if not r.encoding or r.encoding.lower() == "iso-8859-1":
        r.encoding = r.apparent_encoding or "utf-8"
    return r.text


def rows_for_item(hub, s, rss_url, upload=True):
    text = fetch(hub, s, rss_url)
    if text is None:
        return None
    items = parse_rss(text)
    rows = []
    for it in items:
        facts = {"text_chars": 0}
        pdf = fetch(hub, s, it["pdf_url"], binary=True)
        if pdf:
            if upload:
                stem = re.sub(r"[^A-Za-z0-9]+", "-", it["pdf_url"].rsplit("/", 1)[-1])[:80]
                try:
                    hub.upload_many([(f"pdfs/{stem}", pdf, "application/pdf")])
                except Exception:
                    pass
            txt = pdf_text(pdf)
            facts = extract_vacancies(txt)
            facts["text_chars"] = len(txt)
        rid = "upsc-" + re.sub(r"[^a-z0-9]+", "-", (facts.get("adv_no") or it["adv_no"] or it["pdf_url"]).lower()).strip("-")[:60]
        rows.append((rid, {"board": "UPSC", "state": "India (central)",
                           "title": it["title"], "adv_no": facts.get("adv_no") or it["adv_no"],
                           "pdf_url": it["pdf_url"], "pub_date": it["pub_date"],
                           "vacancies_total": facts.get("vacancies_total"),
                           "posts": facts.get("posts") or [],
                           "reservation": facts.get("reservation"),
                           "closing_date": facts.get("closing_date"),
                           "pdf_text_chars": facts.get("text_chars", 0),
                           "source": "RSS + PDF"}))
    return rows


def local(rss_url=RSS):
    hub = LocalHub()
    s = requests.Session()
    if ca_bundle:
        try:
            s.verify = ca_bundle()
        except Exception:
            pass
    rows = rows_for_item(hub, s, rss_url, upload=False) or []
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
            try:
                rows = rows_for_item(hub, s, item["payload"].get("rss_url", RSS))
            except Exception as e:
                hub.complete([item["key"]], "failed",
                             error=f"parse: {type(e).__name__}: {e}"[:200])
                continue
            if rows is None:
                hub.complete([item["key"]], "failed", error="rss did not load")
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
        local(sys.argv[2] if len(sys.argv) > 2 else RSS)
    else:
        main()
