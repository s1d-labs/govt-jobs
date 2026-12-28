# govt-jobs

Government job notices in India as structured records in the s1d-labs scrape pool. Every record links to the official notice.
A fact that the notice does not state (number of posts, last date) stays empty; nothing is invented.

## Projects and tasks

| Project | Task | Source |
|---|---|---|
| `govt-jobs-sites` | `sites` | 1,259 official sites in `sources.json`; each notice is opened, saved and read |
| `govt-jobs-keralapsc` | `listings` | Kerala PSC gazette table |
| `govt-jobs-ssc` | `ssc_api` | SSC `liveExams` JSON API |
| `govt-jobs-upsc` | `upsc_rss` | UPSC RSS feed + advertisement PDFs |
| `govt-jobs-mpsc` | `mpsc_api` | Maharashtra PSC encrypted JSON API |

## The `sites` task

- One queue item per site; a site with many notices is split into parts of about 40 (`PER_ITEM`).
- Setup seeds the sites in `FIRST_BATCH` (`family.py`: a list of hosts, a number, or `None` for all). Check each batch on scrape.s1d.me, then make the list longer and run setup again.
- To read all sites again later, raise `ROUND`.
- Record: `host, body, state, title, url, listing_page, kind, read_by, signals, file, text_start`; for `kind = advert` also `posts`
  (with `posts_from` and `posts_quote`), `posts_values`, `advert_no`, `last_date`, `walk_in_date`, `listed_from`, `listed_until`.
- `kind`: `advert`, `other` (result, corrigendum, circular ...), `unreadable`, `not opened`.
- `posts` is filled only when the notice states one clear number. Notices with a table per post get `posts_values` or nothing.
- PDFs whose old Hindi font gives a nonsense text layer are read as images, like scans.
- A site that gives nothing three times goes on the hub's failures list. A site with a bot check is left alone.
- `state` is where the body belongs; central bodies are `All India`.

`sources.json` is made by `probe-results/make_family_sources.py` in the jobsdoor folder.

## Run it without the hub

```bash
pip install -r requirements.txt pytest \
  "scrape-hub-client @ git+https://github.com/s1d-labs/runner@sdk-stable#subdirectory=sdk"
# Tesseract languages: the apt line in scrape.json, or TESSDATA_PREFIX=~/.local/share/tessdata on ajeesh's box
python sites.py --local https://coimbatore.nic.in/notice_category/recruitment/ 3
python -m pytest tests -q
scrape-check --items 4 --env MAX_NOTICES=5
```
