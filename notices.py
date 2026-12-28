"""Pure functions for the `sites` task: find job notices on a page, judge a notice by its text, read the vacancy facts.
No network, no hub: tested in tests/test_notices.py. A fact the notice does not state stays None."""
import re
from datetime import date
from urllib.parse import unquote, urljoin, urlparse

import lxml.html

JOB = re.compile(
    r"recruit|vacanc|walk[- ]?in|\badvt|advertis|engagement of|appointment of|\bposts? of|apprentice|hiring|job opening|contractual|"
    r"applications? (are )?invited|invit\w+ (online )?applications?|filling up|भर्ती|नियुक्ति|रिक्त|विज्ञापन|भरती|जाहिरात|পদে|নিয়োগ|நியமன|"
    r"ஆட்சேர்ப்பு|ભરતી|ನೇಮಕಾತಿ|నియామక|നിയമന|ਭਰਤੀ|ନିଯୁକ୍ତି", re.I)
NOT_JOB = re.compile(
    r"admission|dealer|counsell?ing|fraudulent|inaugurat|advertise with|\bresults?\b|syllabus|answer ?key|admit card|hall ticket|merit list|"
    r"appointment order|office order|\bneet\b|entrance|सुधारित|वेळापत्रक|शुद्धि?पत्र|संशोधित|पूरक|interview dates?|document verification|verification|re-?medical|trade test|extension of|extended|re-?schedul|revised (date|schedule)|application form (for|of)|exam(ination)? rules|gazette|select(ed|ion)? list|list of (selected|eligible|candidates|provisional)|selected candidates|call letter|e-?admit|intimation of|reservation register|addend|shortlist|short[- ]list|marks|interview (schedule|list|call|result)|tender|quotation|recruitment rules?|promotion rules|service rules|eligible|"
    r"invit\w* (e-?)?bids?|bids? for|hiring of (office|vehicle|taxi|cab|car|premises|building|accommodation)|cut[- ]?off|exam(ination)? (date|centre|schedule)|corrigendum|cancel|postpone|amendment|deficien|proceedings|user manual|guideline|"
    r"परिणाम|निविदा|प्रवेश पत्र|भर्ती नियम", re.I)
NAV = re.compile(
    r"^(recruitments?|careers?|vacanc(y|ies)|jobs?|advertisements?|current openings?|recruitment (rules|notices?|cell|portal|policy.*)|notices?|"
    r"view all|archives?|past.*|more|apply online|.{0,9})$", re.I)
FILE = re.compile(r"\.(pdf|docx?|jpe?g|png)($|[?#])", re.I)

SIGNALS = {k: re.compile(v, re.I) for k, v in {
    "posts": r"no\.? ?of (the )?(posts?|vacanc)|number of (posts?|vacanc)|vacanc(y|ies)|name of (the )?posts?|\bposts? of\b|\bposition|"
             r"पद(ों|ांची|ांसाठी|ाचे|नाम)?(?!\w)|रिक्त|જગ્યા|பணியிட|ഒഴിവ|ಹುದ್ದೆ|పోస్టు|ఖాళీ|শূন্যপদ|পদ",
    "apply": r"last date|closing date|walk[- ]?in|apply (online|in|on|through)|applications? (are |is )?(hereby )?invited|"
             r"invit\w+ (online )?applications?|how to apply|applications? from|(interested|eligible|willing) (and \w+ )?"
             r"(candidates?|officers?|persons?|applicants?)|application form|आवेदन|अंतिम (तिथि|दिनांक)|अर्ज|અરજી|விண்ணப்ப|അപേക്ഷ|ಅರ್ಜಿ|దరఖాస్తు|আবেদন",
    "qualification": r"qualification|eligibility|\bdegree\b|graduat|diploma|योग्यता|अर्हता|पात्रता|લાયકાત|தகுதி|യോഗ്യത|ವಿದ್ಯಾರ್ಹತೆ|అర్హత|যোগ্যতা",
    "age": r"age limit|upper age|maximum age|minimum age|years of age|age ?:|exceed(ing)? \d+ years|below \d+ years|आयु|उम्र|वयोमर्यादा|"
           r"વય|வயது|പ്രായ|ವಯೋ|వయస్సు|বয়স",
    "pay": r"pay (level|scale|matrix|band)|level[- ]\d+|remuneration|consolidated|stipend|emolument|salary|honorarium|per month|fellowship|"
           r"वेतन|मानदेय|मानधन|પગાર|ஊதிய|ശമ്പള|ವೇತನ|వేతన|বেতন"}.items()}
OTHER_HEAD = re.compile(
    r"\bresults?\b|select(ion|ed)? list|merit list|admit card|answer key|shortlisted|short[- ]?listed|list of (eligible|candidates|provisionally)|"
    r"marks obtained|syllabus|notice inviting (tender|quotation)|\btender\b|quotation|recruitment rules|परिणाम|चयन सूची|निविदा", re.I)
ADVERT_HEAD = re.compile(r"advert|invit|walk[- ]?in|विज्ञापन|जाहिरात", re.I)
squash = lambda t: " ".join((t or "").split())
letters = lambda t: len(re.sub(r"[\W_]", "", t or ""))


def decode(data, content_type=""):
    """UTF-8 when the bytes are UTF-8, whatever the page declares (a wrong charset makes lxml stop early); then the declared charset."""
    data = data.replace(b"\0", b"")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        m = re.search(r"charset=[\"']?([\w-]+)", content_type + " " + data[:3000].decode("latin-1"), re.I)
        try:
            text = data.decode(m[1] if m else "utf-8", "replace")
        except LookupError:
            text = data.decode("utf-8", "replace")
    return re.sub(r"^\s*<\?xml[^>]*\?>", "", text)


def job_links(html, base):
    """[{"title", "url"}] of the job notices on a listing page, in page order. A table row's text is the title: the link says only "View"."""
    out = {}
    for a in lxml.html.fromstring(html).iter("a", "iframe", "embed", "object"):
        href = (a.get("href") or a.get("src") or a.get("data") or "").strip()
        if not href or href.lower().startswith(("#", "javascript:", "mailto:", "tel:", "data:", "blob:")):
            continue
        text = squash(a.text_content())
        row = next(a.iterancestors("tr"), None)
        in_row = squash(row.text_content()) if row is not None else ""
        title = in_row[:400] if 0 < len(in_row) < 1500 else text        # a longer "row" is a page laid out with a table
        try:
            url = urljoin(base, href)
            path = unquote(urlparse(url).path)
        except ValueError:          # "http://[::1" and the like
            continue
        if not url.startswith(("http://", "https://")) or url.split("#")[0].rstrip("/") == base.split("#")[0].rstrip("/"):
            continue
        if re.search(r"appl\w*[-_ %20]*form|proforma|\bformat\b", path, re.I):          # the link is a blank form, not the notice
            continue
        by_title = JOB.search(title) and not NAV.match(title)
        by_file = FILE.search(url) and JOB.search(path.replace("_", " ").replace("-", " "))
        if not (by_title or by_file) or NOT_JOB.search(title):
            continue
        key = url.split("#")[0]
        style = "embedded" if a.tag != "a" else "table row" if title != text else "file link" if by_file and not by_title else "link"
        if key not in out or len(title) > len(out[key][0]):
            out[key] = (title or path.rsplit("/", 1)[-1], style)
    return [{"title": t[:300], "url": u, "style": st} for u, (t, st) in out.items()]


def signals(text):
    return [k for k, r in SIGNALS.items() if r.search(text)]


STRONG_TITLE = re.compile(r"hiring|intake|recruitment (notice|rally)|recruitment$|advertis|invit\w+ applications?|applications? (are )?invited|engagement of|recruitment (of|for|to)|walk[- ]?in|filling up|deputation|vacancy circular", re.I)


INVITES = re.compile(r"invit\w+ (online )?applications?|applications? (are )?invited|invites? online", re.I)


def judge(text, title="", html=False):
    """("advert" | "other" | "unreadable", signals). An advert names posts, says how to apply, and gives a qualification, age or pay."""
    t = squash(text)
    sig = signals(t)
    if letters(t) < 120:
        return "unreadable", sig
    if NOT_JOB.search(title) or (OTHER_HEAD.search(t[:350]) and not ADVERT_HEAD.search(t[:700])):
        return "other", sig
    if "posts" in sig and "apply" in sig and len(sig) >= (4 if html else 3):
        return "advert", sig
    if not html and "apply" in sig and len(sig) >= 4 and JOB.search(title):
        return "advert", sig
    if "apply" in sig and STRONG_TITLE.search(title) and (("posts" in sig) or len(sig) >= 2 or INVITES.search(title)):
        return "advert", sig
    return "other", sig


def garbled(text):
    """A text layer in an old font (Krutidev and others) has letters but none of the words of a notice: read the page as an image."""
    return letters(text) > 250 and len(signals(squash(text))) < 2


# --- facts -----------------------------------------------------------------------------------------------------------------------
DIGITS = str.maketrans("०१२३४५६७८९০১২৩৪৫৬৭৮৯੦੧੨੩੪੫੬੭੮੯૦૧૨૩૪૫૬૭૮૯୦୧୨୩୪୫୬୭୮୯௦௧௨௩௪௫௬௭௮௯౦౧౨౩౪౫౬౭౮౯೦೧೨೩೪೫೬೭೮೯൦൧൨൩൪൫൬൭൮൯", "0123456789" * 9)
WORD_N = {w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
_N = r"(?P<n>\d{1,2},\d{3}|\d{1,5}|" + "|".join(WORD_N) + r")"
_GAP = r"\s*(?:\(\s*\w+\s*\)\s*)?(?:nos?\.?\s*)?"
_KIND = r"(?:(?:vacant|temporary|contractual|regular|tentative|unfilled|backlog|various|project|permanent|purely)\s+){0,3}"
TOTAL = re.compile(
    r"(?:total\s*(?:no\.?|number)?\s*(?:of\s*)?(?:posts?|vacanc(?:y|ies)|positions?)|कुल\s*(?:रिक्त\s*)?(?:पद|पदों की संख्या|रिक्तियां))"
    r"\s*(?:is|are)?\s*[:=\-–|]*\s*" + _N + r"\b(?!\s*[./-]\s*\d)", re.I)
_FIELD = r"(?:(?:no|number)\.?\s*of\s*(?:the\s*)?(?:posts?|vacanc(?:y|ies)|positions?)|पदों की संख्या|पद की संख्या|पद संख्या)(?:\s*\(s\))?"
# "No. of posts: 5"; without a colon only "05" or "5 (Five)", because a table header is followed by the serial number of its first row
FIELD = re.compile(_FIELD + r"(?:\s*[:=\-–|]+\s*" + _N + r"\b|\s+(?P<z>0\d{1,3}|\d{1,4}(?=\s*\(\s*[A-Za-z]{3,})|(?:" + "|".join(WORD_N) + r")(?=\s*\(\s*\d))\b)(?!\s*[./-]\s*\d)", re.I)
TABLE = re.compile(r"(?:vacanc(?:y|ies)|posts?|positions?)\b[^\d\n]{0,25}?(?P<n>\d{1,3})\s*(?:nos?\b\.?|\(\s*[a-z]{3,}\s*\)|posts?\b)", re.I)
COUNT = re.compile(r"(?<![\w./])(?<!\d-)" + _N + _GAP + r"(?:of\s+)?" + _KIND + r"(?:posts?\b(?!-)|vacanc(?:y|ies)\b|positions?\b|रिक्त पद|पदों|पद(?!\w))", re.I)
# "more than one post", "one vacancy: six candidates", "01 post reserved for PwBD", "Page 1 of 11 Posts", "Group-13" (an OCR reading of
# Group-B), "RA-3 position": figures that are not the size of the recruitment
NOT_COUNT_BEFORE = re.compile(r"(more than|any|only|each|either|at least|per|out of|than|for the|level|scale|page|page \d+ of|clause|para|serial|sl\.?|"
                              r"no\.?|\d[.)]|group[ -]|\(\w+\))\s*$", re.I)
NOT_COUNT_AFTER = re.compile(r"^\W*(will be|shall be|(is|are) reserved|reserved|:|/|per\b|each\b|at a time|higher|lower|below|above|की संख्या|"
                             r"without|only one)", re.I)
POST_CODE = re.compile(r"\b[A-Z]{1,4}-$")


def _num(s):
    s = s.lower().replace(",", "")
    return WORD_N.get(s) or int(s)


EXAMPLE_AFTER = re.compile(r"candidates will be|maximum (number )?of \d+ candidates|ratio of|\d+ times|per post|for each post", re.I)


def _is_size(m, text):
    """Is this "N posts" the size of the recruitment, by the words around it?"""
    before, after = text[max(0, m.start() - 25):m.start()], text[m.end():m.end() + 25]
    if m.start() == 0 and m["n"].isdigit() and not m[0].lower().endswith("s"):          # "1 Vacancy circular for ...": the row's serial number
        return False
    if POST_CODE.search(before) and re.fullmatch("[1-9]", m["n"]):
        return False
    if EXAMPLE_AFTER.search(text[m.end():m.end() + 90]) or re.search(r"(example|e\.g\.?|if there are|suppose)[ ,:]*(for |the below mentioned )?$", before, re.I):
        return False
    return not (NOT_COUNT_AFTER.search(after) or NOT_COUNT_BEFORE.search(before))


def _hits(rx, text):
    out = []
    for m in rx.finditer(text):
        n = _num(m["n"] or m["z"]) if rx is FIELD else _num(m["n"])
        if rx is COUNT and not _is_size(m, text):
            continue
        if re.match(r"\W*(\(\w+\)\W*)?each\b", text[m.end():m.end() + 15], re.I):
            continue
        if 0 < n <= 60000 and not 1990 <= n <= 2035:
            out.append((n, squash(text[max(0, m.start() - 40):m.end() + 40])))
    return out


SINGULAR = re.compile(r"\b(?:for|to fill(?: up)?|filling(?: up)?(?: of)?|engagement as|appointment (?:of|as)|recruitment (?:of|for)) (?:the |a |an |one |1 )?(?:vacant )?(?:post|position|vacancy) (?:of|as|for)\b", re.I)
PLURAL = re.compile(r"\b(?:posts|positions|vacancies|openings)\b|\bpost\(s\)|पदों", re.I)


def posts(title, text):
    """{"posts", "posts_from", "posts_quote"}: the size of the recruitment, only when the notice states it once and clearly: a stated total,
    the title, one "No. of posts" field, or one figure "N posts" near the start. A notice with a figure per post and no total gives
    posts = None and the figures in posts_values: adding them up would count bilingual and repeated tables twice."""
    title, text = squash(title).translate(DIGITS), squash(text).translate(DIGITS)[:20000]
    for name, rx, body in (("total", TOTAL, text), ("title", COUNT, title), ("field", FIELD, text), ("table", TABLE, text), ("text", COUNT, text[:6000])):
        h = _hits(rx, body)
        values = {n for n, _ in h}
        if not values:
            continue
        if len(values) == 1 and (len(h) == 1 or name == "total" or values != {1}):       # "one post of X and one post of Y" is not 1
            return {"posts": h[0][0], "posts_from": name, "posts_quote": h[0][1][:160]}
        return {"posts": None, "posts_values": [n for n, _ in h][:20]}
    one = SINGULAR.search(text[:1500])
    if one and not PLURAL.search(text[:1500]):
        return {"posts": 1, "posts_from": "singular post", "posts_quote": squash(text[max(0, one.start() - 30):one.end() + 50])[:160]}
    return {"posts": None}


MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
DATE = re.compile(r"(?<!\d)(\d{1,2})\s*[./:-]\s*(\d{1,2})\s*[./:-]\s*(20\d\d|\d\d)(?!\d)|(?<!\d)(\d{1,2})\s*(?:st|nd|rd|th)?\s*(?:day of\s*)?[ .,-]*" + _MON +
                  r"[ .,'-]*(20\d\d)|\b" + _MON + r"\s*(\d{1,2})\s*(?:st|nd|rd|th)?[ ,]+(20\d\d)", re.I)


def dates(text):
    out = []
    for m in DATE.finditer(text.translate(DIGITS)):
        g = m.groups()
        if g[0]:
            d, mo, y = int(g[0]), int(g[1]), int(g[2])
        elif g[3]:
            d, mo, y = int(g[3]), MONTHS[g[4][:3].lower()], int(g[5])
        else:
            d, mo, y = int(g[7]), MONTHS[g[6][:3].lower()], int(g[8])
        try:
            v = date(y + 2000 if y < 100 else y, mo, d)
        except ValueError:
            continue
        if 2000 <= v.year <= 2035:
            out.append((m.start(), v))
    return out


# the shared government site template (S3WaaS) ends a row with "start date end date View (2 MB)"
ROW_DATES = re.compile(r"(\d{2}/\d{2}/20\d\d) (\d{2}/\d{2}/20\d\d)(?: Accessible Version ?:)? ?(?:View|Download)?\b", re.I)
LAST = re.compile(r"last (?:date|day)|closing|close date|dead ?line|end date|on or before|not later than|latest by|(?:up ?to|till|until|before)\s+(?=\d)|अंतिम (?:तिथि|दिनांक|तारीख)|शेवट(?:चा|ची) (?:दिनांक|तारीख)", re.I)
WALKIN = re.compile(r"walk[- ]?in[- ]?(?:interview|selection|test)?|वॉक[- ]?इन", re.I)
ADVT = re.compile(r"(?:advt\.?|advertisement|adv\.|notification|विज्ञापन)\s*(?:no|number|nos|संख्या|सं|क्रमांक)\s*[.:\-–]*\s*([A-Za-z0-9][\w./()&-]{1,45})", re.I)


NOT_DEADLINE = re.compile(r"\b(edit|correction|modif\w*|window|fee|interview|walk|age|as on|exam|test|result)\b[^.]{0,8}$", re.I)


def _after(rx, text, span, skip=None):
    for m in rx.finditer(text):
        if skip and skip.search(text[max(0, m.start() - 16):m.start()]):
            continue
        near = dates(text[m.end():m.end() + span])
        if near:
            return near[0][1].isoformat()
    return None


def facts(title, text, with_posts=True):
    both = squash(title) + " \n " + squash(text)[:20000]
    no = next((m[1].rstrip(".-/(,") for m in ADVT.finditer(both) if re.search(r"\d", m[1])), None)
    out = {**(posts(title, text) if with_posts else {}), "advert_no": no, "last_date": _after(LAST, both, 110, NOT_DEADLINE)}
    row = ROW_DATES.search(squash(title))
    if row and len(ds := dates(" ".join(row.groups()))) == 2 and ds[0][1] <= ds[1][1]:
        out["listed_from"], out["listed_until"] = (d.isoformat() for _, d in ds)
    if WALKIN.search(both[:3000]):
        out["walk_in_date"] = _after(WALKIN, both, 160)
    nd, src = notice_date(title, text, out)
    out["notice_date"], out["notice_date_from"] = nd, src
    if nd and out["last_date"] and out["last_date"] < nd:      # a last date before the notice: a typo in the notice or the wrong date
        out["last_date_raw"], out["last_date"] = out["last_date"], None
    return out


SCRIPTS = {"Devanagari": (0x900, 0x97F), "Bengali": (0x980, 0x9FF), "Gurmukhi": (0xA00, 0xA7F), "Gujarati": (0xA80, 0xAFF), "Odia": (0xB00, 0xB7F),
           "Tamil": (0xB80, 0xBFF), "Telugu": (0xC00, 0xC7F), "Kannada": (0xC80, 0xCFF), "Malayalam": (0xD00, 0xD7F)}


def scripts(text):
    """{"Latin": 0.8, "Devanagari": 0.2}: share of the letters in each script (only shares of 5 % or more)."""
    n, c = 0, {}
    for ch in text or "":
        if not ch.isalpha():
            continue
        n += 1
        name = next((k for k, (a, b) in SCRIPTS.items() if a <= ord(ch) <= b), "Latin" if ord(ch) < 0x250 else "Other")
        c[name] = c.get(name, 0) + 1
    return {k: round(v / n, 2) for k, v in sorted(c.items(), key=lambda t: -t[1]) if n and v / n >= 0.05}


NOT_NOTICE_DATE = re.compile(r"interview|walk[- ]?in|last|closing|age|as on|exam|test|before|upto|till|from|opens?|start", re.I)
DATED = re.compile(r"\b(?:dated?|dt\.?|date of (?:issue|publication))\b\W{0,5}|दिनांक\W{0,4}|दिनाँक\W{0,4}", re.I)


def notice_date(title, text, facts_out):
    """(iso date, where it came from): the listing row's start date, a date in the title, then the first date in the first lines of the notice."""
    if facts_out.get("listed_from"):
        return facts_out["listed_from"], "listing"
    body = squash(text)[:900]
    ok = lambda d: d.year >= 2015 and d.isoformat() not in (facts_out.get("last_date"), facts_out.get("last_date_raw"))
    for m in DATED.finditer(body):
        d = [v for _, v in dates(body[m.end():m.end() + 40]) if ok(v)]
        if d:
            return d[0].isoformat(), "text"
    for src, b in (("title", squash(title)), ("text", body)):
        for pos, v in dates(b):
            if ok(v) and not NOT_NOTICE_DATE.search(b[max(0, pos - 40):pos]):
                return v.isoformat(), src
    return None, None
