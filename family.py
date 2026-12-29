"""What this family scrapes: government job notices in India.

FAMILY must equal the repo name (s1d-labs/govt-jobs). Projects:
  sites   sources.json: official sites whose job notices were opened and read before they were listed (task `sites`)
  keralapsc  listings, its gazette table
  ssc     ssc_api, JSON API      upsc   upsc_rss, RSS + PDF      mpsc   mpsc_api, encrypted JSON API

sources.json is made by jobsdoor/probe-results/make_family_sources.py. A site with its own project is not in it.

WARNING: seed_queue keeps existing keys. Changing a payload under an existing item key will NOT update the seeded item: use a new key
(raise ROUND) when pages change or when the sites are to be read again.
"""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).parent
FAMILY = json.loads((HERE / "scrape.json").read_text())["family"]

ROUND = 7            # part of every key: raise it to read all sites again
# Batches of 10 sites (batches.json, chosen to mix district sites, institutes, research bodies, boards, PSUs and ministries). ACTIVE is the number
# of batches in the queue: raise it, run Setup, look at the records, repeat. Seeding again keeps the items that exist.
BATCHES = json.loads((HERE / "batches.json").read_text())
ACTIVE = 20
PER_ITEM = 40        # notices per queue item, so that one item takes minutes, not hours
FIRST_BATCH = [h for b in BATCHES[:ACTIVE] for h in b]
# hosts whose server did not answer a GitHub runner abroad: their items go to the project that borrows an Indian proxy
PROXY_HOSTS = set(json.loads((HERE / "proxy_hosts.json").read_text()))
# sites whose list is built by script: read in a browser (and through the proxy, because the pool's runners abroad get no answer)
JS_HOSTS = {"cgpolice.gov.in"}


def site_items(limit=FIRST_BATCH, proxy=False, js=False):
    """One item per site, more for a site with many notices (each part takes its share of the links). The order is mixed by a hash of
    the host, so neighbours in the queue are on different servers and the first batch is a fair sample."""
    sites = json.loads((HERE / "sources.json").read_text())
    if isinstance(limit, list):
        sites = [s for s in sites if s["host"] in limit]
        assert len(sites) == len(limit), f"not in sources.json: {set(limit) - {s['host'] for s in sites}}"
    else:
        sites = sorted(sites, key=lambda s: hashlib.sha1(s["host"].encode()).hexdigest())[:limit]
    sites = [s for s in sites if (s["host"] in JS_HOSTS) == js and ((s["host"] in PROXY_HOSTS and s["host"] not in JS_HOSTS) == proxy or js)]
    out = []
    for s in sites:
        parts = max(1, -(-s["links"] // PER_ITEM))
        for n in range(parts):
            out.append((n, {"key": f"r{ROUND + (3 if js else 0)}-{s['host']}" + (f"-{n + 1}of{parts}" if parts > 1 else ""),
                            "payload": {"host": s["host"], "name": s["name"], "state": s["state"], "pages": s["pages"], "part": n, "parts": parts,
                                        **({"api": "employment_news"} if s["host"] == "employmentnews.gov.in" else {}),
                                        "expected": max(1, round(s["links"] / parts))}}))
    return [i for _, i in sorted(out, key=lambda x: x[0])]


PROJECTS = [
    {
        "name": f"{FAMILY}-sites",
        "title": "Job notices of verified official sites (each notice opened and read)",
        "task": "sites",
        "target": "govt-jobs-sites",      # a label: every item is another host
        "env": {},
        "probe": None,                    # many hosts: no single health check means anything
        "unit_label": "site", "record_label": "notice",
        "threads": 4, "delay_ms": 700, "max_workers": 10,
        "items": site_items(),
    },
    *([{
        "name": f"{FAMILY}-sites-in",
        "title": "Job notices of sites that refuse runners abroad (through an Indian proxy)",
        "task": "sites",
        "target": "govt-jobs-sites-in",
        "env": {"GIVE_UP": "6"},
        "probe": None,
        "unit_label": "site", "record_label": "notice",
        "proxy": "IN", "threads": 2, "delay_ms": 1000, "max_workers": 4,
        "items": site_items(FIRST_BATCH, proxy=True),
    }] if site_items(FIRST_BATCH, proxy=True) else []),
    *([{
        "name": f"{FAMILY}-sites-js",
        "title": "Job notices of sites whose list is built by script (browser, Indian proxy)",
        "task": "sites",
        "target": "govt-jobs-sites-js",
        "env": {"RENDER": "1", "GIVE_UP": "5"},
        "probe": None,
        "unit_label": "site", "record_label": "notice",
        "proxy": "IN", "threads": 1, "delay_ms": 1000, "max_workers": 2,
        "items": site_items(FIRST_BATCH, js=True),
    }] if site_items(FIRST_BATCH, js=True) else []),
    {
        "name": f"{FAMILY}-keralapsc",
        "title": "Kerala PSC notifications (HTML table)",
        "task": "listings",
        "target": "www.keralapsc.gov.in",
        "env": {},
        "probe": f"{FAMILY}:keralapsc",
        "unit_label": "notifications page", "record_label": "gazette notice",
        "threads": 1, "delay_ms": 1000,
        "items": [{"key": "notifications",
                   "payload": {"url": "https://www.keralapsc.gov.in/notifications",
                               "board": "Kerala PSC", "state": "Kerala", "mode": "table",
                               "expected": 20}}],
    },
    {
        "name": f"{FAMILY}-ssc",
        "proxy": "IN",
        "title": "SSC live examinations (JSON API)",
        "task": "ssc_api",
        "target": "ssc.gov.in",
        "env": {},
        "probe": f"{FAMILY}:ssc",
        "unit_label": "API response", "record_label": "exam",
        "threads": 1, "delay_ms": 1000,
        "items": [{"key": "liveexams",
                   "payload": {"api_url": "https://ssc.gov.in/api/admin/5.1/liveExams",
                               "expected": 1}}],
    },
    {
        "name": f"{FAMILY}-upsc",
        "title": "UPSC recruitment advertisements (RSS + PDF)",
        "task": "upsc_rss",
        "target": "upsc.gov.in",
        "env": {},
        "probe": f"{FAMILY}:upsc",
        "unit_label": "RSS feed", "record_label": "advertisement",
        "threads": 1, "delay_ms": 1000,
        "items": [{"key": "rss",
                   "payload": {"rss_url": "https://www.upsc.gov.in/rss-feed/",
                               "expected": 2}}],
    },
    {
        "name": f"{FAMILY}-mpsc",
        "title": "Maharashtra PSC advertisements (encrypted JSON API)",
        "task": "mpsc_api",
        "target": "mpsc.gov.in",
        "env": {},
        "probe": f"{FAMILY}:mpsc",
        "unit_label": "API response", "record_label": "advertisement",
        "threads": 1, "delay_ms": 1000,
        "items": [{"key": "getcontentdata-8",
                   "payload": {"api_url": "https://mpsc.gov.in/web/api/v1/getcontentdata/8",
                               "expected": 1000}}],
    },
]

PROBES = [
    {"name": f"{FAMILY}:keralapsc", "url": "https://www.keralapsc.gov.in/", "expect": "Kerala Public Service Commission"},
    {"name": f"{FAMILY}:mpsc", "url": "https://mpsc.gov.in/", "expect": "Maharashtra"},
    {"name": f"{FAMILY}:ssc", "url": "https://ssc.gov.in/", "expect": "Staff Selection Commission"},
    {"name": f"{FAMILY}:upsc", "url": "https://upsc.gov.in/", "expect": "Union Public Service Commission"},
]
