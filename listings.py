"""Task `listings`: HTML table / link-list boards (Kerala PSC, BPSC, ...).

Try without the hub: python listings.py --local <url> [board] [mode]
Pure parse(): tested on saved pages in tests/.
"""
import gzip
import hashlib
import json
import os
import re
import sys
import time
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from scrape_hub_client import HubClient, LocalHub, timed_get

try:
    from scrape_hub_client import ca_bundle
except Exception:  # pragma: no cover
    ca_bundle = None

PROJECT = os.environ.get("SCRAPE_POOL_PROJECT", "")
DEADLINE = time.time() + float(os.environ.get("SCRAPE_MAX_HOURS", "1")) * 3600 - 120
UA = "s1d-labs scraper (https://github.com/s1d-labs) - govt-jobs family"


def slug(s, n=60):
    s = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return s[:n].strip("-") or "notice"


def _rid(board, url, title, seen):
    stem = Path_stem(url) if url else slug(title)
    base = f"{slug(board, 20)}-{stem}"
    if url:
        base += "-" + hashlib.sha1(url.encode()).hexdigest()[:6]
    n = seen.get(base, 0) + 1
    seen[base] = n
    return base if n == 1 else f"{base}-{n}"


def Path_stem(url):
    name = urlparse(url).path.rsplit("/", 1)[-1]
    name = re.sub(r"\.[a-z0-9]+$", "", name, flags=re.I)
    return slug(name) if name else "notice"


def _col(headers, *words):
    # Word priority first: "description" beats a generic "title" column
    # even when Title appears earlier in the header row (RRB pattern).
    for w in words:
        for i, h in enumerate(headers):
            if w in h:
                return i
    return None


def parse(page, base_url, board, state="", mode="auto"):
    """[(record_id, data)] for one listing page. Pure: test on saved pages."""
    if mode not in ("auto", "table", "links"):
        raise ValueError(f"unknown mode {mode!r}")
    soup = BeautifulSoup(page, "lxml")
    out, seen = {}, {}

    def add(title, url, extra):
        title = re.sub(r"\s+", " ", title or "").strip()
        if len(title) < 4:
            return
        if url:
            low_u = url.lower()
            if not low_u.startswith(("http://", "https://")):
                for scheme in ("https://", "http://"):
                    i = low_u.find(scheme)
                    if i > 0:
                        url = url[i:]
                        break
        url = urljoin(base_url, url) if url else ""
        key = (url, title.lower())
        if key in out:
            return
        rid = _rid(board, url, title, seen)
        out[key] = (rid, {"board": board, "state": state, "title": title[:300],
                          "url": url, **extra})

    if mode in ("auto", "table"):

        def _cells(row):
            els, texts = [], []
            for c in row.find_all(["td", "th"]):
                if c.find_parent("tr") is not row:
                    continue
                try:
                    span = int(c.get("colspan") or 1)
                except (TypeError, ValueError):
                    span = 1
                for _ in range(max(1, span)):
                    els.append(c)
                    texts.append(c.get_text(" ", strip=True))
            return els, texts

        for table in soup.find_all("table"):
            # Rows of this table only: page-layout tables nest real tables
            # inside cells, and find_all("tr") would walk into them.
            trs = [tr for tr in table.find_all("tr") if tr.find_parent("table") is table]
            if len(trs) < 2:
                continue
            _hels, head_texts = _cells(trs[0])
            head = [t.lower() for t in head_texts]
            if not (1 <= len(head) <= 10):
                continue
            heads_nc = [h if "file" not in h else "" for h in head]
            ti = _col(heads_nc, "subject", "details", "description", "title", "name")
            if ti is None or len(head[ti]) > 40:
                continue
            ci = _col(head, "categor", "advert", "advt", "cen", "no.")
            di = _col(head, "last", "date", "closing")
            for tr in trs[1:]:
                cell_els, cells = _cells(tr)
                if len(cells) <= ti or len(cells[ti]) < 8:
                    continue
                if re.fullmatch(r"(\d{4}-\d{2}-\d{2}|\d{2}[-/]\d{2}[-/]\d{4})", cells[ti].strip()):
                    continue
                title_anchors = [a["href"] for a in cell_els[ti].find_all("a", href=True)] \
                    if ti < len(cell_els) else []
                row_anchors = [a["href"] for a in tr.find_all("a", href=True)]

                def _pick(pool):
                    return next((h for h in pool if ".pdf" in h.lower()),
                                next((h for h in pool
                                      if not h.lower().startswith(("javascript:", "#"))), ""))

                href = _pick(title_anchors) or _pick(row_anchors)
                extra = {"source": "table"}
                if ci is not None and ci < len(cells):
                    extra["category_or_ref"] = cells[ci][:120]
                if di is not None and di < len(cells):
                    extra["last_date_raw"] = cells[di][:40]
                add(cells[ti], href or base_url, extra)

    if mode in ("auto", "links"):
        KW = re.compile(r"notice|notification|advert|vacanc|recruit|advt|result|exam", re.I)
        MEDIA = re.compile(r"\.(jpg|jpeg|png|gif|mp4|apk|css|js|ico)(\?|#|$)", re.I)

        def _anchor_ok(href, text, strong_only=False):
            if not href or href.lower().startswith(("#", "javascript:", "mailto:", "tel:")):
                return False
            if MEDIA.search(href) or "{{" in text:
                return False
            low = href.lower()
            if "viewdocument.aspx" in low:
                return len(text) >= 30
            if "open_pdf" in low:
                return len(text) >= 20
            if "/file/" in low:
                return len(text) >= 30
            if "getfile/" in low:
                return len(text) >= 30 and bool(KW.search(href) or KW.search(text))
            if re.search(r"index\.aspx\?page=\d+&tabid=10", href, re.I):
                return len(text) >= 50 and bool(KW.search(text))
            if strong_only:
                return ".pdf" in low and len(text) >= 15
            if ".pdf" in low:
                return len(text) >= 4
            return len(text) >= 15 and bool(KW.search(href) or KW.search(text))

        for a in soup.find_all("a", href=True):
            href = a["href"]
            text = a.get_text(" ", strip=True)
            if "postback" in href.lower():
                if len(text) >= 15:
                    m = re.search(r"__doPostBack\((?:&#39;|')([^'\"]+)", href)
                    add(text, base_url, {"source": "postback",
                                          "postback_target": m.group(1) if m else ""})
                continue
            if not _anchor_ok(href, text, strong_only=bool(out)):
                continue
            stem = re.sub(r"\.[a-z0-9]+$", "", href.rsplit("/", 1)[-1], flags=re.I)
            if len(text) < 20:
                text = f"{text} — {stem}" if text else stem
            add(text, href,
                {"source": "pdf-link" if ".pdf" in href.lower() else "page-link"})

    if mode in ("auto", "links") and not out:
        # Row fallback (after anchors): anchor text is often just "View"
        # or empty; the title is a cell. Scan every <tr> — AJAX fragments
        # arrive without a <table> wrapper (KPSC pattern).
        for tr in soup.find_all("tr"):
            anchors = [a["href"] for a in tr.find_all("a", href=True)]
            href = next((h for h in anchors
                         if re.search(r"getfile/|/exam/|before_login_file_download_view", h, re.I)), "")
            if not href:
                continue
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            cells = [c for c in cells if c]
            if not cells:
                continue
            title = max(cells, key=len)
            if len(title) >= 15:
                add(title, href, {"source": "table-row"})

    return list(out.values())


def fetch(hub, session, url):
    r = timed_get(hub, session, url, timeout=30, headers={"User-Agent": UA})
    if r is None or r.status_code != 200:
        return None
    if not r.encoding or r.encoding.lower() == "iso-8859-1":
        r.encoding = r.apparent_encoding or "utf-8"
    return r.text


def local(url, board="Board", mode="auto"):
    hub = LocalHub()
    s = requests.Session()
    if ca_bundle:
        try:
            s.verify = ca_bundle()
        except Exception:
            pass
    page = fetch(hub, s, url)
    rows = parse(page, url, board, mode=mode) if page else []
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
            p = item["payload"]
            page = fetch(hub, s, p["url"])
            if page is None:
                hub.complete([item["key"]], "failed", error="page did not load")
                continue
            hub.upload_many([(f"pages/{item['key']}.html.gz",
                              gzip.compress(page.encode()), "application/gzip")])
            try:
                rows = parse(page, p["url"], p.get("board", "Board"), p.get("state", ""),
                             p.get("mode", "auto"))
            except Exception as e:
                hub.complete([item["key"]], "failed",
                             error=f"parse: {type(e).__name__}: {e}"[:200])
                continue
            if not rows and p.get("expected", 0) >= 10:
                hub.complete([item["key"]], "failed",
                             error=f"0 rows (expected {p['expected']})")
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
        local(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "Board",
              sys.argv[4] if len(sys.argv) > 4 else "auto")
    else:
        main()
