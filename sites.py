"""Task `sites`: the job notices of many different official sites (sources.json), one queue item per site, or per part of a big site.

Each item: open the site's listing pages, take the links that are job notices, download each notice, read it (pdftotext, or Tesseract for
scans and for PDFs whose old Hindi font gives a nonsense text layer), store one record per notice. The file and its text go to the bucket.
Every item is a different host, so `target` is a label; politeness is per host inside the process (one request at a time, a pause between).

Try without the hub: python sites.py --local <listing url> [max notices]
"""
import gzip
import hashlib
import json
import os
import re
import ssl
import subprocess
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import lxml.etree
import lxml.html
import requests
from requests.adapters import HTTPAdapter
from scrape_hub_client import HubClient, LocalHub, ca_bundle, count_request, stop_flag

import notices

PROJECT = os.environ.get("SCRAPE_POOL_PROJECT", "")
DEADLINE = time.time() + float(os.environ.get("SCRAPE_MAX_HOURS", "1")) * 3600 - 300
MAX_NOTICES = int(os.environ.get("MAX_NOTICES", "0"))       # per item; 0 = all (a small number is for tests)
UA = "Mozilla/5.0 (compatible; s1d-labs scraper; +https://github.com/s1d-labs) govt-jobs"
MAX_FILE = 25_000_000
GIVE_UP = int(os.environ.get("GIVE_UP", "3"))                                                # attempts at a site that gives nothing, then it goes on the failures list
STOP = stop_flag(install=False)
CA = ca_bundle()
OCR = threading.Semaphore(max(1, (os.cpu_count() or 2) - 1))
SCRIPT_LANG = {"Devanagari": "hin+mar", "Gujarati": "guj", "Tamil": "tam", "Telugu": "tel", "Kannada": "kan", "Malayalam": "mal",
               "Bengali": "ben", "Gurmukhi": "pan", "Oriya": "ori"}
TOOL_ENV = {**os.environ, "OMP_THREAD_LIMIT": "1"}


class Stopped(Exception):
    pass


class NoAnswer(Exception):
    pass


class Tls(HTTPAdapter):
    """Old government servers: legacy renegotiation and small keys. Certificates are checked unless verify=False."""

    def __init__(self, verify):
        self.check = verify
        super().__init__(max_retries=0)

    def context(self):
        c = ssl.create_default_context(cafile=CA)
        c.options |= ssl.OP_LEGACY_SERVER_CONNECT
        c.set_ciphers("DEFAULT:@SECLEVEL=1")
        if not self.check:
            c.check_hostname, c.verify_mode = False, ssl.CERT_NONE
        return c

    def init_poolmanager(self, *a, **k):
        super().init_poolmanager(*a, ssl_context=self.context(), **k)

    def proxy_manager_for(self, proxy, **k):          # the same settings for connections that go through the hub's proxy
        return super().proxy_manager_for(proxy, ssl_context=self.context(), **k)


class Site:
    """One host's session: a pause between requests, and a note when its certificate cannot be verified."""
    locks = defaultdict(threading.Lock)

    def __init__(self, hub):
        self.hub, self.unverified, self.last = hub, set(), 0.0
        self.s = {}
        for ok in (True, False):
            s = self.s[ok] = requests.Session()
            s.verify = CA if ok else False
            s.headers.update({"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9,hi;q=0.8"})
            s.mount("https://", Tls(ok))

    def get(self, url, cap, form=None):
        """(final url, bytes, content type). Raises NoAnswer with the reason."""
        host = urlsplit(url).hostname or ""
        gap = max(0.7, self.hub.settings.get("delay_ms", 0) / 1000)
        for attempt in (1, 2):
            if STOP.is_set() or time.time() > DEADLINE:
                raise Stopped
            time.sleep(max(0.0, self.last + gap - time.monotonic()))
            t0, status = time.monotonic(), None
            try:
                with self.s[host not in self.unverified].request("POST" if form else "GET", url, data=form,
                                                                timeout=(15, 100), stream=True) as r:
                    status, body = r.status_code, b""
                    for chunk in r.iter_content(65536):
                        body += chunk
                        if len(body) > cap:
                            raise NoAnswer("file too large")
                        if time.monotonic() - t0 > 150:
                            raise NoAnswer("too slow")
                    if status == 200 and body:
                        return r.url, body, r.headers.get("Content-Type", "")
                    raise NoAnswer(f"HTTP {status}" if status != 200 else "empty answer")
            except requests.exceptions.SSLError as e:
                if "CERTIFICATE_VERIFY_FAILED" in str(e) and host not in self.unverified:
                    self.unverified.add(host)
                    self.hub.metric("tls_unverified")
                    continue
                raise NoAnswer(f"TLS error: {str(e)[-90:]}") from e
            except (requests.RequestException, UnicodeError) as e:
                if attempt == 2 or status is not None:
                    raise NoAnswer(type(e).__name__) from e
                self.last = time.monotonic() + 3
            finally:
                count_request(self.hub, status, time.monotonic() - t0)
                self.last = max(self.last, time.monotonic())
        raise NoAnswer("no answer")


def tool(cmd, data, timeout):
    return subprocess.run(cmd, input=data, capture_output=True, timeout=timeout, env=TOOL_ENV).stdout


def ocr_langs(img):
    osd = tool(["tesseract", "-", "-", "--psm", "0"], img, 60).decode("utf-8", "replace")
    m = re.search(r"Script: (\w+)", osd)
    if not m:
        return "eng+hin"
    return "eng" if m[1] in ("Latin", "Cyrillic", "Greek") else "eng+" + SCRIPT_LANG.get(m[1], "hin")


def read_pdf(data, title):
    """(text, "text" | "ocr", why OCR). OCR stops at the first page that settles what the notice is, after at most 4 pages."""
    layer = tool(["pdftotext", "-l", "12", "-layout", "-", "-"], data, 60).decode("utf-8", "replace")
    if notices.letters(layer) > 250 and not notices.garbled(layer):
        return layer, "text", ""
    why = "garbled font" if notices.letters(layer) > 250 else "scan" if not notices.letters(layer) else "short text layer"
    text, langs = "", None
    with OCR:
        for page in "1234":
            img = tool(["pdftoppm", "-r", "170", "-gray", "-f", page, "-l", page, "-singlefile", "-png", "-"], data, 60)
            if not img:
                break
            langs = langs or ocr_langs(img)
            text += tool(["tesseract", "-", "-", "-l", langs, "--psm", "3"], img, 150).decode("utf-8", "replace") + "\n"
            if page > "1" and notices.judge(text, title)[0] == "advert":
                break
    return text, "ocr", why


def html_text(data, ctype=""):
    data = notices.decode(data, ctype)
    d = lxml.html.fromstring(data)
    files = [h for h in d.xpath("//iframe/@src|//embed/@src|//object/@data") if re.search(r"pdf|view|doc", h, re.I)]
    files += [h for h in d.xpath("//a/@href") if re.search(r"\.pdf($|\?)|/uploads?/|attachment|getfile|download", h, re.I) and not re.search(r"\.(jpe?g|png|gif|css|js|zip)($|\?)", h, re.I)]
    for x in d.xpath("//script|//style|//nav|//header|//footer|//select|//noscript"):
        x.drop_tree()
    text = d.text_content()
    if notices.letters(text) < 120:                          # the page keeps its notice inside <header> or <nav>
        d = lxml.html.fromstring(data)
        for x in d.xpath("//script|//style"):
            x.drop_tree()
        text = d.text_content()
    return text, files


def read_notice(site, url, title, inner=False):
    """What the notice behind a link says: {"kind", "read_by", "signals", "file_url", "text", "data", "ext"}"""
    final, data, ctype = site.get(url, MAX_FILE)
    out = {"file_url": final, "data": data}
    if data.lstrip()[:5] == b"%PDF-":
        text, by, why = read_pdf(data, title)
        kind, sig = notices.judge(text, title)
        return {**out, "kind": kind, "read_by": by, "ocr_why": why, "signals": sig, "text": text, "ext": "pdf"}
    if data[:4] == b"\x89PNG" or data[:3] == b"\xff\xd8\xff":            # a notice that is a picture
        with OCR:
            try:
                text = tool(["tesseract", "-", "-", "-l", ocr_langs(data), "--psm", "3"], data, 150).decode("utf-8", "replace")
            except subprocess.TimeoutExpired:
                text = ""
        kind, sig = notices.judge(text, title)
        return {**out, "kind": kind, "read_by": "ocr", "ocr_why": "image file", "signals": sig, "text": text, "ext": "png" if data[:1] == b"\x89" else "jpg"}
    if data[:4] in (b"PK\x03\x04", b"\xd0\xcf\x11\xe0", b"Rar!"):
        ext = {b"PK": "zip", b"\xd0\xcf": "doc", b"\x89P": "png", b"Ra": "rar"}.get(data[:2], "jpg")
        return {**out, "kind": "unreadable", "read_by": f"not read ({ext} file)", "signals": [], "text": "", "ext": ext}
    text, files = html_text(data, ctype)
    kind, sig = notices.judge(text, title, html=True)
    if kind != "advert" and not inner and 0 < len(files) <= 12:
        try:
            r = read_notice(site, urljoin(final, files[0]), title, inner=True)
            if r["kind"] == "advert":
                return r
        except (NoAnswer, ValueError):
            pass
    return {**out, "kind": kind, "read_by": "html", "signals": sig, "text": text, "ext": "html"}


RENDER_SRC = r'''
import os
import sys
from urllib.parse import unquote, urlsplit

from playwright.sync_api import sync_playwright

url = sys.argv[1]
opts = {"headless": True, "args": ["--no-sandbox"]}
if os.environ.get("CHROME"):
    opts["executable_path"] = os.environ["CHROME"]
if os.environ.get("SCRAPE_PROXY"):
    u = urlsplit(os.environ["SCRAPE_PROXY"])
    opts["proxy"] = {"server": f"http://{u.hostname}:{u.port}", "username": unquote(u.username or ""), "password": unquote(u.password or "")}
with sync_playwright() as p:
    b = p.chromium.launch(**opts)
    page = b.new_context(ignore_https_errors=True, locale="en-IN").new_page()
    page.goto(url, timeout=60000, wait_until="domcontentloaded")
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:  # a page that never goes quiet is read as it is
        pass
    page.wait_for_timeout(2000)
    sys.stdout.write(page.content())
    b.close()
'''


def render_html(url):
    """The page after its scripts ran (Chromium, through the pool's proxy when there is one). Installs the browser on first use."""
    for attempt in (1, 2):
        r = subprocess.run([sys.executable, "-c", RENDER_SRC, url], capture_output=True, timeout=150, env=TOOL_ENV)
        if r.returncode == 0 and r.stdout:
            return r.stdout
        if attempt == 1 and b"Executable doesn't exist" in r.stderr:
            subprocess.run([sys.executable, "-m", "playwright", "install", "--with-deps", "chromium"], capture_output=True, timeout=600, check=True)
            continue
        raise NoAnswer("render failed: " + " | ".join((r.stderr.decode("utf-8", "replace").strip().splitlines() or ["no output"])[-3:])[-380:])
    raise NoAnswer("render failed")


def employment_news(hub, site, p):
    """Employment News is a weekly journal: its API lists the issues (the adverts are inside each issue's PDF). One record per issue."""
    stored = 0
    for page in (1, 2, 3):
        final, body, _ = site.get(f"https://employmentnews.gov.in/backend/api/archive-papers-api?lang=en&page={page}", 2_000_000)
        for x in json.loads(body)["papers"]["data"]:
            hub.record(f"employmentnews.gov.in-issue-{x['id']}", {"host": p["host"], "body": p["name"], "state": "All India", "kind": "journal issue", "title": x["title"],
                                                                  "url": "https://employmentnews.gov.in/", "notice_date": x["date"], "issue_id": x["id"], "readable": x.get("readable"),
                                                                  "note": "weekly journal; the adverts are inside the issue PDF"})
            stored += 1
    return stored


def part_of(url, parts):
    return int(hashlib.sha1(url.encode()).hexdigest()[:8], 16) % parts


def do_item(hub, item):
    """(notices stored, adverts, why nothing) for one queue item."""
    p, site = item["payload"], Site(hub)
    if p.get("api") == "employment_news":
        return employment_news(hub, site, p), 0, ""
    links, why, opened = {}, [], 0
    for n, page in enumerate(p["pages"]):
        try:
            # a page is a URL, or {"url", "form"} for a list that the site's own script loads with a POST
            url, form = (page["url"], page["form"]) if isinstance(page, dict) else (page, None)
            if p.get("render") or os.environ.get("RENDER"):
                final, html, ctype = url, render_html(url), "text/html; charset=utf-8"
            else:
                final, html, ctype = site.get(url, 8_000_000, form)
            found = notices.job_links(notices.decode(html, ctype), final)
        except (NoAnswer, lxml.etree.LxmlError, ValueError, subprocess.TimeoutExpired) as e:
            why.append(f"{url}: {e}"[:450])
            continue
        opened += 1
        if p.get("part", 0) == 0:
            hub.upload_many([(f"pages/{p['host']}/{n}.html.gz", gzip.compress(html), "application/gzip")])
        for x in found:
            links.setdefault(x["url"], {**x, "page": url})
    todo = [x for x in links.values() if part_of(x["url"], p.get("parts", 1)) == p.get("part", 0)]
    if MAX_NOTICES:
        todo = todo[:MAX_NOTICES]
    stored = adverts = 0
    for x in todo:
        rid = f"{p['host']}-{hashlib.sha1(x['url'].encode()).hexdigest()[:12]}"
        rec = {"host": p["host"], "body": p["name"], "state": p.get("state") or None, "title": x["title"], "url": x["url"], "listing_page": x["page"]}
        try:
            r = read_notice(site, x["url"], x["title"])
        except NoAnswer as e:
            hub.failure("notice", x["url"], str(e), host=p["host"])
            hub.record(rid, {**rec, "kind": "not opened", "reason": str(e)})
            stored += 1
            continue
        except (lxml.etree.LxmlError, ValueError, subprocess.TimeoutExpired) as e:
            hub.failure("notice", x["url"], f"not read: {type(e).__name__}", host=p["host"])
            hub.record(rid, {**rec, "kind": "unreadable", "reason": type(e).__name__})
            stored += 1
            continue
        text = notices.squash(r["text"])
        files = [(f"notices/{p['host']}/{rid[-12:]}.{r['ext']}", r["data"], "application/pdf" if r["ext"] == "pdf" else "application/octet-stream")]
        if text:
            files.append((f"notices/{p['host']}/{rid[-12:]}.txt.gz", gzip.compress(r["text"].encode()), "application/gzip"))
        up = hub.upload_many(files)
        rec.update(kind=r["kind"], read_by=r["read_by"], signals=r["signals"], file=up[0]["key"], file_sha256=up[0]["sha256"],
                   text_start=text[:1500], text_chars=len(text), ext=r["ext"], scripts=notices.scripts(text))
        if r.get("ocr_why"):
            rec["ocr_why"] = r["ocr_why"]
        rec["listing_style"] = x.get("style")
        if r["file_url"] != x["url"]:
            rec["file_url"] = r["file_url"]
        if urlsplit(r["file_url"]).hostname in site.unverified:
            rec["tls_unverified"] = True
        if r["kind"] != "advert" and text:
            rec.update(notices.facts(x["title"], r["text"], with_posts=False))
        if r["kind"] == "advert":
            rec.update(notices.facts(x["title"], r["text"]))
            adverts += 1
            hub.metric("adverts")
            hub.metric("posts_found", int(rec["posts"] is not None))
        hub.metric("notice_" + r["read_by"].split()[0])
        hub.record(rid, rec)
        stored += 1
    if stored:
        hub.clear_failure("site", p["host"])
        return stored, adverts, ""
    if opened and links:
        return 0, 0, ""                                       # this part of the site has no links today
    return 0, 0, "; ".join(why) if not opened else "the page opened but shows no job notices"


def run_item(hub, item):
    key, p = item["key"], item["payload"]
    with Site.locks[p["host"]]:
        try:
            n, _, why = do_item(hub, item)
        except Stopped:
            hub.complete([key], "failed", error="time is up, back to the queue")
            return
        except Exception as e:  # noqa: BLE001: one site never stops the worker; the hub shows the reason
            hub.error()
            hub.complete([key], "failed", error=f"{type(e).__name__}: {e}"[:200])
            return
    if not why:
        hub.complete([key], "done", fetched=n)
    elif item.get("attempts", 0) < GIVE_UP:
        hub.complete([key], "failed", error=why[:450])
    else:
        hub.failure("site", p["host"], why, name=p["name"])
        hub.complete([key], "done", fetched=0)


def work(hub):
    """Keep `threads` sites in flight; read the hub's speed again before each claim."""
    with ThreadPoolExecutor(32) as pool:
        running, empty = set(), False
        while (running or not empty) and not STOP.is_set() and time.time() < DEADLINE:
            st = hub.settings
            while not empty and not st.get("paused") and len(running) < max(1, int(st.get("threads", 4))):
                items = hub.claim(1, steal=True, retry_failed=True)
                st = hub.settings
                if not items:
                    empty = not st.get("paused")
                    break
                running.add(pool.submit(run_item, hub, items[0]))
            if running:
                done, running = wait(running, timeout=15, return_when=FIRST_COMPLETED)
                for f in done:
                    f.result()
            elif not empty:
                STOP.wait(5)


def check_tools():
    """A missing OCR language would give empty text without an error, so stop at the start."""
    have = set(subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, check=True, env=TOOL_ENV).stdout.split())
    need = {"eng", "osd"} | {x for v in SCRIPT_LANG.values() for x in v.split("+")}
    subprocess.run(["pdftotext", "-v"], capture_output=True, check=True)
    if need - have:
        sys.exit(f"Tesseract languages missing: {sorted(need - have)} (see the setup step in scrape.json)")


def main():
    check_tools()
    stop_flag()
    requests.packages.urllib3.disable_warnings()             # sites whose certificate cannot be verified are marked in their records
    if sys.argv[1:2] == ["--local"]:
        url = sys.argv[2]
        globals()["MAX_NOTICES"] = int(sys.argv[3]) if len(sys.argv) > 3 else 5
        hub = LocalHub(items=[{"key": "local", "payload": {"host": urlsplit(url).hostname, "name": urlsplit(url).hostname, "pages": [url]}}])
        work(hub)
        hub.close()
        return
    hub = HubClient(PROJECT, job_index=int(os.environ.get("SCRAPE_JOB_INDEX", "0")), total_jobs=int(os.environ.get("SCRAPE_TOTAL_JOBS", "1")))
    try:
        work(hub)
    except BaseException as e:
        hub.close("failed", f"{type(e).__name__}: {e}"[:200])
        raise
    if STOP.is_set():
        hub.close("failed", "stopped by signal")
    else:
        hub.close()


if __name__ == "__main__":
    main()
