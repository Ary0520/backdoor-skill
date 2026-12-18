"""Public, key-free sources: startup signals, open roles, and addresses a page actually prints."""
import concurrent.futures as cf
import datetime as dt
import email.utils
import html
import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse as up
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET

UA = "Mozilla/5.0 (compatible; startup-research/1.0)"
TIMEOUT = 25
MAX_BYTES = 6_000_000
UTC = dt.timezone.utc


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_Redirects)


def _public(url):
    u = up.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError(f"not a web address: {url}")
    for fam in {a[4][0] for a in socket.getaddrinfo(u.hostname, None)}:
        if not ipaddress.ip_address(fam.split("%")[0]).is_global:
            raise ValueError(f"not a public address: {u.hostname}")


def get(url, accept="*/*"):
    _public(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with _opener.open(req, timeout=TIMEOUT) as r:
        raw = r.read(MAX_BYTES)
        return r.geturl(), raw.decode(r.headers.get_content_charset() or "utf-8", "replace")


def get_json(url):
    return json.loads(get(url, "application/json")[1])


def text_of(markup):
    s = re.sub(r"(?is)<(script|style|noscript|svg)\b.*?</\1>", " ", markup)
    s = re.sub(r"(?i)<(p|br|li|div|h\d|tr)\b[^>]*>", "\n", s)
    return re.sub(r"[ \t]+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def domain_of(url):
    h = (up.urlsplit(url if "//" in url else "//" + url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def root_domain(host):
    p = host.lower().strip(".").split(".")
    two = {"co.in", "co.uk", "com.au", "co.jp", "com.br", "com.sg", "co.nz", "org.uk", "net.in", "org.in"}
    return ".".join(p[-3:]) if ".".join(p[-2:]) in two else ".".join(p[-2:])


# ---------------------------------------------------------------- signals

def _iso(ts):
    return dt.datetime.fromtimestamp(ts, UTC).date().isoformat()


def yc(since_year=None):
    since_year = since_year or dt.date.today().year - 3
    out = []
    for c in get_json("https://yc-oss.github.io/api/companies/hiring.json"):
        m = re.search(r"(20\d\d)", c.get("batch") or "")
        if not m or int(m.group(1)) < since_year or not c.get("website"):
            continue
        out.append(dict(
            company=c["name"], domain=domain_of(c["website"]), kind="hiring",
            title=f"{c['name']} (YC {c['batch']}) is hiring", url=c.get("url") or f"https://www.ycombinator.com/companies/{c['slug']}",
            date=None, source="yc", one_liner=c.get("one_liner") or "", team_size=c.get("team_size"),
            location=c.get("all_locations") or "", stage=c.get("stage") or "",
            text=" ".join([c.get("long_description") or "", " ".join(c.get("tags") or []), c.get("subindustry") or "",
                           " ".join(c.get("regions") or [])])[:1500]))
    return out


EMAIL = re.compile(r"[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)+", re.I)
SPOKEN = re.compile(r"\b([a-z0-9][a-z0-9._+-]*)\s*(?:\[|\(|\{|<)\s*at\s*(?:\]|\)|\}|>)\s*([a-z0-9-]+(?:\s*(?:\.|[\[({<]\s*dot\s*[\])}>])\s*[a-z0-9-]+)+)", re.I)
NOT_MAIL = re.compile(r"\.(png|jpe?g|gif|svg|webp|css|js|woff2?)$|^(you|name|email|user|your|john|jane|first|someone)@|@(example|domain|email|company|sentry|yourcompany|wixpress)\b|sentry", re.I)


def emails_in(text):
    t = re.sub(r"\\+u00([0-7][0-9a-f])", lambda m: chr(int(m.group(1), 16)), text, flags=re.I)     # addresses inside page scripts
    t = html.unescape(up.unquote(t))
    found = {m.group(0).lower().rstrip(".") for m in EMAIL.finditer(t)}
    for m in SPOKEN.finditer(t):
        host = re.sub(r"\s*[\[({<]\s*dot\s*[\])}>]\s*", ".", m.group(2), flags=re.I).replace(" ", "")
        found.add(f"{m.group(1)}@{host}".lower())
    return {e for e in found if not NOT_MAIL.search(e) and len(e) < 80}


def hn_hiring(months=1):
    hits = get_json("https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=12")["hits"]
    out = []
    for h in [x for x in hits if "who is hiring" in x["title"].lower()][:months]:
        for c in get_json(f"https://hn.algolia.com/api/v1/items/{h['objectID']}").get("children") or []:
            if not c.get("text"):
                continue
            body = text_of(c["text"])
            head = body.split("\n")[0]
            parts = [p.strip() for p in head.split("|")]
            if len(parts) < 2 or len(parts[0]) > 70 or re.match(r"seeking (work|freelanc)", head, re.I):
                continue
            links = [html.unescape(x) for x in re.findall(r'href="([^"]+)"', c["text"])]
            name = re.sub(r"\(?https?://\S+\)?", "", parts[0]).strip(" -()")
            stage = (re.search(r"pre-?seed|seed|series [a-h]", parts[0], re.I) or [""])[0].lower()
            name = re.sub(r"\s*\(.*$", "", name).strip()
            mails = sorted(emails_in(body))
            hosts = [domain_of(x) for x in links]
            hosts = [x for x in hosts if not re.search(r"ashbyhq|greenhouse|lever\.co|workable|linkedin|github|notion|google|ycombinator|youtube|twitter|x\.com|gem\.com|rippling|bamboohr|smartrecruiters|grnh\.se|bit\.ly|forms\.gle|docs\.google|calendly|wellfound|workatastartup|typeform|airtable|jobvite|icims|workday|techcrunch|dover\.com|breezy|recruitee|teamtailor|personio|substack|medium|bloomberg|forbes|wikipedia|goo\.gl|tinyurl", x)]
            dom = hosts[0] if hosts else (mails[0].split("@")[1] if mails else "")
            if re.search(r"gmail|outlook|proton|yahoo|hotmail", dom):
                dom = ""
            out.append(dict(company=name, domain=root_domain(dom) if dom else "", kind="hiring", title=head[:300],
                            url=f"https://news.ycombinator.com/item?id={c['id']}", date=c["created_at"][:10], source="hn_hiring",
                            one_liner="", team_size=None, location=" | ".join(parts[1:5])[:160], stage=stage,
                            text=body[:2500], emails=mails))
    return out


def hn_launches(days=45, min_points=8):
    since = int((dt.datetime.now(UTC) - dt.timedelta(days=days)).timestamp())
    out = []
    for tag, floor in (("launch_hn", 1), ("show_hn", min_points * 5)):
        q = f"https://hn.algolia.com/api/v1/search_by_date?tags={tag}&numericFilters=created_at_i>{since},points>{floor}&hitsPerPage=100"
        for h in get_json(q.replace(">", "%3E"))["hits"]:
            m = re.match(r"(?:Launch|Show) HN:\s*(.+?)(?:\s*\((YC [A-Z]+\d+)\))?\s*(?:[–—:-]\s+(.*))?$", h["title"])
            if not m:
                continue
            body = text_of(h.get("story_text") or "")
            u = h.get("url") or next(iter(re.findall(r"https?://[^\s)\"'<>]+", body)), "")
            d = domain_of(u) if u else ""
            if re.search(r"github\.|youtube|huggingface|twitter|x\.com|medium|substack|arxiv|apple\.com|google\.com", d):
                d = ""
            if tag == "show_hn" and not d:
                continue
            out.append(dict(company=m.group(1).strip()[:80], domain=root_domain(d) if d else "", kind="launch", title=h["title"],
                            url=f"https://news.ycombinator.com/item?id={h['objectID']}", date=h["created_at"][:10], source=tag,
                            one_liner=(m.group(3) or "")[:200], team_size=None, location="", stage="", text=body[:2500],
                            emails=sorted(emails_in(body)), maker=h.get("author")))
    return out


RAISE = re.compile(r"^(?:exclusive:\s*)?(?:[\w&' .-]{0,45}?\b(?:startup|platform|firm|company|maker|brand)\s+)?(?P<co>[A-Z0-9][\w.&' -]{1,45}?)(?:,[^,]{3,80},)?\s+(?:has\s+)?(?:raises|raised|secures|bags|lands|closes|nets|gets|picks up|snags|mops up|scores)\s+(?P<what>.*?(?:\$|₹|€|£|Rs\.?|INR|USD|mn|million|crore|cr\b|seed|series [a-c]).*)", re.I)
NOT_NAME = re.compile(r"\b(startup|co-?founder|founder|ceo|company|companies|platform|biotech|firm|capital|ventures|partners|fund|ex-|former|this|here|how|why|week)\b|-based\b", re.I)
AMOUNT = re.compile(r"(?:\$|€|£|USD)\s?([\d.]+)\s?(m\b|mn\b|million)", re.I)
BIG = re.compile(r"series [d-h]\b|\bipo\b|\bdebt\b|billion|\bbn\b|fund (?:i|ii|iii|iv|v)\b", re.I)


def funding(region="both", days=21):
    feeds = ["https://techcrunch.com/category/venture/feed/", "https://techcrunch.com/category/startups/feed/"]
    q = ["startup raises seed", "raises pre-seed funding", "raises series A startup"]
    loc = {"us": ("en-US", "US", "US:en"), "in": ("en-IN", "IN", "IN:en")}
    for r in (["us", "in"] if region == "both" else [region]):
        hl, gl, ceid = loc.get(r, loc["us"])
        feeds += [f"https://news.google.com/rss/search?q={up.quote(x + f' when:{days}d')}&hl={hl}&gl={gl}&ceid={ceid}" for x in q]
    if region in ("in", "both"):
        feeds += ["https://entrackr.com/rss", "https://inc42.com/feed/", "https://yourstory.com/feed"]
    cut = dt.date.today() - dt.timedelta(days=days)
    out, seen = [], set()

    def one(f):
        try:
            return f, ET.fromstring(get(f)[1].encode())
        except Exception as e:                      # one dead feed must not stop the morning
            return f, e
    errors = []
    with cf.ThreadPoolExecutor(8) as ex:
        for f, tree in ex.map(one, feeds):
            if isinstance(tree, Exception):
                errors.append(f"{domain_of(f)}: {type(tree).__name__}")
                continue
            for it in tree.iter("item"):
                title = html.unescape((it.findtext("title") or "").strip())
                title = re.sub(r"\s+-\s+[^-]{2,40}$", "", title) if "news.google" in f else title
                m = RAISE.match(title)
                if not m or BIG.search(title):
                    continue
                try:
                    d = email.utils.parsedate_to_datetime(it.findtext("pubDate")).date()
                except Exception:
                    d = dt.date.today()
                co = re.sub(r"^[A-Z][\w ]+-based\s+", "", m.group("co").strip(" '"))
                amt = AMOUNT.search(title)
                if NOT_NAME.search(co) or len(co.split()) > 4 or (amt and float(amt.group(1)) > 80):
                    continue
                if d < cut or co.lower() in seen:
                    continue
                seen.add(co.lower())
                out.append(dict(company=co, domain="", kind="funding", title=title, url=it.findtext("link"), date=d.isoformat(),
                                source=domain_of(f), one_liner="", team_size=None, location="",
                                stage=(re.search(r"pre-?seed|seed|pre-series a|series [a-c]", title, re.I) or [""])[0].lower(),
                                text=text_of(it.findtext("description") or "")[:800]))
    return out, errors


def collect(region="both"):
    jobs = {"yc": yc, "hn_hiring": hn_hiring, "hn_launches": hn_launches, "funding": lambda: funding(region)}
    out, report = [], {}
    with cf.ThreadPoolExecutor(4) as ex:
        futs = {ex.submit(f): k for k, f in jobs.items()}
        for fu in cf.as_completed(futs):
            k = futs[fu]
            try:
                r = fu.result()
                if k == "funding":
                    r, errs = r
                    if errs:
                        report["funding_errors"] = errs
                report[k] = len(r)
                out += r
            except Exception as e:
                report[k] = f"failed: {type(e).__name__}: {e}"
    return out, report


# ---------------------------------------------------------------- open roles

def open_roles(slugs):
    """Public job-board APIs. Slugs are guesses at the board name, so a miss means nothing."""
    def ashby(s):
        return [dict(title=j["title"], location=j.get("location"), remote=j.get("isRemote"), url=j["jobUrl"], posted=(j.get("publishedAt") or "")[:10])
                for j in get_json(f"https://api.ashbyhq.com/posting-api/job-board/{up.quote(s)}")["jobs"]]

    def greenhouse(s):
        return [dict(title=j["title"], location=(j.get("location") or {}).get("name"), url=j["absolute_url"], posted=(j.get("updated_at") or "")[:10])
                for j in get_json(f"https://boards-api.greenhouse.io/v1/boards/{up.quote(s)}/jobs")["jobs"]]

    def lever(s):
        return [dict(title=j["text"], location=(j.get("categories") or {}).get("location"), url=j["hostedUrl"], posted=_iso(j["createdAt"] / 1000))
                for j in get_json(f"https://api.lever.co/v0/postings/{up.quote(s)}?mode=json")]
    for s in dict.fromkeys(slugs):
        for name, f in (("ashby", ashby), ("greenhouse", greenhouse), ("lever", lever)):
            try:
                jobs = f(s)
            except Exception:
                continue
            if jobs:
                return dict(board=name, slug=s, roles=jobs)
    return dict(board=None, roles=[])


# ---------------------------------------------------------------- contacts

PATHS = ["", "about", "about-us", "team", "company", "contact", "contact-us", "careers", "jobs", "join", "hiring", "imprint"]
ROLE_BOX = {"founders": ("founders", "founder", "ceo", "cofounders"), "hiring": ("jobs", "careers", "hiring", "talent", "recruiting", "work", "join", "hr", "people"),
            "general": ("hello", "hi", "hey", "contact", "team", "info", "founding", "support", "help", "sales", "press", "legal", "privacy", "security", "admin", "billing", "partnerships", "marketing", "media", "office", "mail", "dpo", "abuse", "noreply", "no-reply", "partners", "feedback", "success", "care", "enquiries", "enquiry", "demo", "bookings", "grievance", "grievances", "grievanceofficer", "nodal", "compliance", "disclosures", "accounts", "invoices", "orders", "returns", "community", "events", "news", "newsletter", "webmaster", "data", "api", "dev", "developers", "customercare", "connect", "start", "ask", "inquiries", "inquiry", "investors", "ir", "legalnotices", "copyright", "dmca", "trust", "security-reports", "onboarding")}
NEVER = {"support", "help", "sales", "press", "legal", "privacy", "security", "billing", "abuse", "noreply", "no-reply", "dpo", "admin", "media", "partnerships", "partners", "marketing", "feedback", "success", "care", "grievance", "grievances", "grievanceofficer", "nodal", "compliance", "disclosures", "accounts", "invoices", "orders", "returns", "newsletter", "webmaster", "customercare", "legalnotices", "copyright", "dmca", "trust", "security-reports", "investors", "ir", "demo", "bookings"}


def not_hiring(addr):
    """Desks that exist for customers, the law or money. Writing to them about a job wastes everyone's time."""
    box = addr.split("@")[0].lower()
    return box in NEVER or bool(re.search(r"support|grievance|custom|complian|noreply|no-reply|billing|legal|privacy|security|abuse|refund|unsubscribe", box))


def classify(addr):
    box = addr.split("@")[0].lower()
    for k, names in ROLE_BOX.items():
        if box in names:
            return k
    return "personal"


def robots_ok(base, url, cache={}):
    if base not in cache:
        rp = urllib.robotparser.RobotFileParser()
        try:
            rp.parse(get(base + "/robots.txt")[1].splitlines())
        except Exception:
            rp.allow_all = True
        cache[base] = rp
    return cache[base].can_fetch(UA, url)


def same_org(addr, domain):
    return root_domain(addr.split("@")[1]) == root_domain(domain)


def find_contacts(domain, extra_urls=()):
    """Addresses printed on the startup's own pages (and any extra page given), each with the page it came from."""
    base = f"https://{domain}"
    urls = [f"{base}/{p}".rstrip("/") for p in PATHS] + list(extra_urls)
    hits, read = {}, []

    def one(u):
        b = "{0.scheme}://{0.netloc}".format(up.urlsplit(u))
        if not robots_ok(b, u):
            return u, None
        try:
            return u, get(u, "text/html")
        except Exception:
            return u, None
    with cf.ThreadPoolExecutor(6) as ex:
        for u, r in ex.map(one, urls):
            if not r:
                continue
            final, page = r
            read.append(final)
            t = text_of(page)
            for e in emails_in(page):
                if not same_org(e, domain) or not_hiring(e):
                    continue
                i = t.lower().find(e)
                hits.setdefault(e, dict(email=e, kind=classify(e), source_url=final,
                                        near=re.sub(r"\s+", " ", t[max(0, i - 120):i + 80]) if i >= 0 else ""))
    order = {"personal": 0, "founders": 1, "hiring": 2, "general": 3}
    return dict(found=sorted(hits.values(), key=lambda h: order[h["kind"]]), pages_read=sorted(set(read)))


def printed_at(addr, url):
    """True only if the page, fetched now, prints this exact address."""
    m = re.match(r"https?://news\.ycombinator\.com/item\?id=(\d+)", url)
    if m:
        item = get_json(f"https://hn.algolia.com/api/v1/items/{m.group(1)}")
        return addr.lower() in emails_in(text_of(item.get("text") or ""))
    return addr.lower() in emails_in(get(url, "text/html")[1])


def mail_host(domain):
    d = get_json(f"https://dns.google/resolve?name={up.quote(domain)}&type=MX")
    mx = [a["data"].split()[-1].rstrip(".") for a in d.get("Answer", []) if a.get("type") == 15]
    return [m for m in mx if m]
