"""Task `mpsc_api`: Maharashtra PSC advertisements (encrypted JSON API).

Endpoint: GET /web/api/v1/getcontentdata/8 with static header
Authorization: |#|#53960616. Body is base64 AES-128-CBC (key=IV=
'1234567812345678', PKCS#7) — both constants are in the site's own
main.*.chunk.js (agent_spa hunt, 23 Dec 2026; ~1,027 records, <1s).

Try without the hub: python mpsc_api.py --local [api_url]
Pure decrypt_mpsc()/parse_mpsc_json(): tested in tests/.
"""
import base64
import gzip
import html as html_lib
import json
import os
import re
import sys
import time

import requests
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from scrape_hub_client import HubClient, LocalHub, timed_get

try:
    from scrape_hub_client import ca_bundle
except Exception:  # pragma: no cover
    ca_bundle = None

PROJECT = os.environ.get("SCRAPE_POOL_PROJECT", "")
DEADLINE = time.time() + float(os.environ.get("SCRAPE_MAX_HOURS", "1")) * 3600 - 120
UA = "s1d-labs scraper (https://github.com/s1d-labs) - govt-jobs family"
API = "https://mpsc.gov.in/web/api/v1/getcontentdata/8"
AUTH = "|#|#53960616"
KEY = b"1234567812345678"


def decrypt_mpsc(b64text):
    """Strict AES-128-CBC decrypt (validate=True base64, PKCS#7 checked)."""
    raw = base64.b64decode("".join((b64text or "").split()), validate=True)
    if not raw or len(raw) % 16 != 0:
        raise ValueError("mpsc ciphertext length is not a multiple of 16")
    dec = Cipher(algorithms.AES(KEY), modes.CBC(KEY)).decryptor()
    plain = dec.update(raw) + dec.finalize()
    pad = plain[-1] if plain else 0
    if pad < 1 or pad > 16 or plain[-pad:] != bytes([pad]) * pad:
        raise ValueError("mpsc pkcs7 padding invalid (wrong key or corrupt body)")
    return plain[:-pad].decode("utf-8")


def parse_mpsc_json(text):
    """[(record_id, data)] from decrypted MPSC JSON. Pure."""
    doc = json.loads(text)
    items = []

    def collect(x, depth=0):
        if depth > 6:
            return
        if isinstance(x, dict):
            if "id" in x or "descInEnglish" in x:
                items.append(x)
            for v in x.values():
                collect(v, depth + 1)
        elif isinstance(x, list):
            for v in x:
                collect(v, depth + 1)

    collect(doc)
    out, seen = [], set()
    for d in items:
        rid_id = d.get("id")
        if not isinstance(rid_id, (str, int)) or str(rid_id) == "" or rid_id in seen:
            continue
        desc = d.get("descInEnglish")
        if not isinstance(desc, str):
            continue
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html_lib.unescape(desc))).strip()
        if len(title) < 4:
            continue
        seen.add(rid_id)
        out.append((f"mpsc-{rid_id}", {
            "board": "MPSC", "state": "Maharashtra", "title": title[:300],
            "url": f"https://mpsc.gov.in/web/api/v1/downloadFile/english/{rid_id}",
            "source": "mpsc api (aes)",
            "advertisement_number": d.get("advertisementNumber"),
            "publication_date": d.get("publicationDate"),
            "file_name": d.get("englishFileName"),
        }))
    return out


def fetch(hub, session, url):
    r = timed_get(hub, session, url, timeout=30,
                  headers={"User-Agent": UA, "Authorization": AUTH,
                           "Accept": "application/json"})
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
    rows = parse_mpsc_json(decrypt_mpsc(text)) if text else []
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
                rows = parse_mpsc_json(decrypt_mpsc(text))
            except Exception as e:
                hub.complete([item["key"]], "failed",
                             error=f"decrypt/parse: {type(e).__name__}: {e}"[:200])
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
