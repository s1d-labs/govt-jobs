"""Print the HTML of a page after its scripts have run. Usage: python render.py URL   (env SCRAPE_PROXY: proxy URL with login; CHROME: path of a browser)
Used by sites.py for the few sites whose lists are built by script (Angular, React)."""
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
