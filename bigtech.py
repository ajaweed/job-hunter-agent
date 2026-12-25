"""Adapters for companies with their own career sites (no Greenhouse/Ashby/Lever board).

Each adapter runs a few keyword searches sorted by newest and pages until postings are older
than the cutoff. Each returns job dicts with: title, location, url, posted (ISO), pay, text.
"""
import concurrent.futures as cf
import datetime as dt
import html
import json
import re
import urllib.parse
import urllib.error
import urllib.request
import time

QUERIES = ["site reliability engineer", "production engineer", "infrastructure engineer",
           "platform engineer", "devops engineer", "cloud engineer", "security engineer",
           "software engineer", "member of technical staff"]
RIPPLING_TITLES = re.compile(r"engineer|technical staff|reliability|infrastructure|devops|\bsre\b", re.I)
MAX_PAGES = 15  # per query, safety cap
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) job-scan/1.0"}


def _get(url: str, data: dict | None = None, headers: dict | None = None):
    h = dict(UA, **(headers or {}))
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        h.update({"Content-Type": "application/json", "Accept": "application/json"})
    for attempt in range(6):
        req = urllib.request.Request(url, data=body, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 5:
                raise
            time.sleep(int(e.headers.get("Retry-After") or 0) or 3 * 2 ** attempt)


def _strip(s) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(s or ""))).strip()


def _iso(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat()


def _old(posted_iso: str, cutoff: dt.date) -> bool:
    return dt.datetime.fromisoformat(posted_iso).date() < cutoff


def amazon(cutoff, pay_from_text):
    out = {}
    for q in QUERIES:
        for page in range(MAX_PAGES):
            url = ("https://www.amazon.jobs/en/search.json?" + urllib.parse.urlencode(
                {"base_query": q, "country": "USA", "sort": "recent", "result_limit": 100, "offset": page * 100}))
            jobs = json.loads(_get(url)).get("jobs", [])
            if not jobs:
                break
            stop = False
            for j in jobs:
                posted = dt.datetime.strptime(j["posted_date"], "%B %d, %Y").replace(tzinfo=dt.timezone.utc).isoformat()
                if _old(posted, cutoff):
                    stop = True
                    continue
                text = _strip(" ".join([j.get("description", ""), j.get("basic_qualifications", ""),
                                        j.get("preferred_qualifications", "")]))
                out[j["job_path"]] = dict(title=j["title"], location=j.get("normalized_location") or j.get("location", ""),
                                          url="https://www.amazon.jobs" + j["job_path"], posted=posted,
                                          pay=pay_from_text(text), text=text)
            if stop:
                break
    return list(out.values())


def microsoft(cutoff, pay_from_text):
    out = {}
    for q in QUERIES:
        for page in range(MAX_PAGES):
            url = ("https://apply.careers.microsoft.com/api/pcsx/search?" + urllib.parse.urlencode(
                {"domain": "microsoft.com", "query": q, "location": "United States", "start": page * 10,
                 "sort_by": "timestamp"}))
            time.sleep(2.5)
            pos = (json.loads(_get(url)).get("data") or {}).get("positions") or []
            if not pos:
                break
            stop = False
            for p in pos:
                posted = _iso(p.get("postedTs") or p.get("creationTs"))
                if _old(posted, cutoff):
                    stop = True
                    continue
                out[p["id"]] = dict(title=p["name"], location="; ".join(p.get("standardizedLocations") or p.get("locations") or []),
                                    url="https://apply.careers.microsoft.com" + p["positionUrl"], posted=posted,
                                    pay="", text=f"Department: {p.get('department', '')}. Work option: {p.get('workLocationOption', '')}.")
            if stop:
                break
    return list(out.values())


def eightfold(domain, base):
    def fetch(cutoff, pay_from_text):
        out = {}
        for q in QUERIES:
            for page in range(MAX_PAGES):
                url = (f"{base}/api/apply/v2/jobs?" + urllib.parse.urlencode(
                    {"domain": domain, "query": q, "start": page * 10, "num": 10, "sort_by": "timestamp"}))
                time.sleep(1)
                pos = json.loads(_get(url)).get("positions") or []
                if not pos:
                    break
                stop = False
                for p in pos:
                    posted = _iso(p["t_create"])
                    if _old(posted, cutoff):
                        stop = True
                        continue
                    text = _strip(p.get("job_description", ""))
                    out[p["id"]] = dict(title=p["name"], location=p.get("location", ""), url=p["canonicalPositionUrl"],
                                        posted=posted, pay=pay_from_text(text), text=text)
                if stop:
                    break
        return list(out.values())
    return fetch


def google(cutoff, pay_from_text):
    out = {}
    for q in QUERIES:
        for page in range(1, MAX_PAGES + 1):
            url = ("https://www.google.com/about/careers/applications/jobs/results?" + urllib.parse.urlencode(
                {"q": q, "location": "United States", "sort_by": "date", "page": page}))
            t = _get(url)
            m = re.search(r"AF_initDataCallback\(\{key: 'ds:1'.*?data:(.*?), sideChannel", t, re.S)
            jobs = (json.loads(m.group(1))[0] or []) if m else []
            if not jobs:
                break
            stop = False
            for j in jobs:
                created = (j[12] or j[13])[0]
                posted = _iso(created)
                if _old(posted, cutoff):
                    stop = True
                    continue
                parts = [x[1] for x in (j[3], j[4], j[10], j[15], j[19]) if isinstance(x, list) and len(x) > 1 and x[1]]
                text = _strip(" ".join(parts))
                slug = re.sub(r"[^a-z0-9]+", "-", j[1].lower()).strip("-")
                out[j[0]] = dict(title=j[1], location="; ".join(l[0] for l in (j[9] or [])),
                                 url=f"https://www.google.com/about/careers/applications/jobs/results/{j[0]}-{slug}",
                                 posted=posted, pay=pay_from_text(text), text=text)
            if stop:
                break
    return list(out.values())


def apple(cutoff, pay_from_text):
    out = {}
    for q in QUERIES:
        for page in range(1, MAX_PAGES + 1):
            url = ("https://jobs.apple.com/en-us/search?" + urllib.parse.urlencode(
                {"search": q, "sort": "newest", "location": "united-states-USA", "page": page}))
            t = _get(url)
            m = re.search(r'window.__staticRouterHydrationData\s*=\s*JSON.parse\("(.*?)"\);', t, re.S)
            if not m:
                break
            data = json.loads(json.loads('"' + m.group(1) + '"'))
            res = ((data.get("loaderData") or {}).get("search") or {}).get("searchResults") or []
            if not res:
                break
            stop = False
            for r in res:
                posted = r["postDateInGMT"].replace("Z", "+00:00")
                posted = re.sub(r"(\.\d{6})\d+", r"\1", posted)
                if _old(posted, cutoff):
                    stop = True
                    continue
                locs = r.get("locations") or []
                loc = "; ".join(", ".join(x for x in (l.get("city"), l.get("stateProvince"), l.get("countryName")) if x) for l in locs)
                out[r["positionId"]] = dict(
                    title=r["postingTitle"], location=loc,
                    url=f"https://jobs.apple.com/en-us/details/{r['positionId']}/{r.get('transformedPostingTitle', '')}",
                    posted=posted, pay="", text=_strip(r.get("jobSummary", "")) + f" Team: {(r.get('team') or {}).get('teamName', '')}")
            if stop:
                break
    return list(out.values())


def workday(host, site):
    tenant = host.split(".")[0]
    api = f"https://{host}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs"

    def days_ago(s: str) -> int:
        s = s.lower()
        if "today" in s:
            return 0
        if "yesterday" in s:
            return 1
        m = re.search(r"(\d+)", s)
        return int(m.group(1)) if m else 999

    def fetch(cutoff, pay_from_text):
        out = {}
        max_days = (dt.date.today() - cutoff).days
        for q in QUERIES:
            for page in range(MAX_PAGES):
                d = json.loads(_get(api, {"searchText": q, "limit": 20, "offset": page * 20, "appliedFacets": {}}))
                posts = d.get("jobPostings") or []
                if not posts:
                    break
                for p in posts:  # Workday search isn't date-sorted, so scan the pages and filter
                    ago = days_ago(p.get("postedOn", ""))
                    if ago > max_days or "30+" in p.get("postedOn", ""):
                        continue
                    posted = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=ago)).isoformat()
                    out[p["externalPath"]] = dict(title=p["title"], location=p.get("locationsText", ""),
                                                  url=f"https://{host}.myworkdayjobs.com/en-US/{site}{p['externalPath']}",
                                                  posted=posted, pay="", text="")
                if (page + 1) * 20 >= d.get("total", 0):
                    break
        return list(out.values())
    return fetch


def rippling(cutoff, pay_from_text):
    """Rippling's own ATS: the list has no dates, so open each engineering job for createdOn and pay."""
    base = "https://api.rippling.com/platform/api/ats/v1/board/rippling/jobs"
    ids = {j["uuid"] for j in json.loads(_get(base)) if RIPPLING_TITLES.search(j["name"])}

    def detail(uuid):
        try:
            return json.loads(_get(f"{base}/{uuid}"))
        except urllib.error.HTTPError as e:
            if e.code == 404:  # closed since the list was fetched
                return None
            raise

    out = []
    with cf.ThreadPoolExecutor(6) as ex:
        for d in ex.map(detail, sorted(ids)):
            if not d or _old(d["createdOn"], cutoff):
                continue
            desc = d.get("description") or {}
            text = _strip(" ".join(desc.get(k) or "" for k in ("role", "company")))
            pay = [f"${r['rangeStart']/1000:.0f}k-${r['rangeEnd']/1000:.0f}k" for r in d.get("payRangeDetails") or []
                   if r.get("currency") == "USD" and r.get("frequency") == "YEAR" and r.get("rangeStart") and r.get("rangeEnd")]
            out.append(dict(title=d["name"], location="; ".join(d.get("workLocations") or []), url=d["url"],
                            posted=d["createdOn"], pay=" / ".join(dict.fromkeys(pay)) or pay_from_text(text), text=text))
    return out


ADAPTERS = {
    "Rippling": rippling,
    "Google": google,
    "Apple": apple,
    "Amazon": amazon,
    "Microsoft": microsoft,
    "Netflix": eightfold("netflix.com", "https://explore.jobs.netflix.net"),
    "Nvidia": workday("nvidia.wd5", "NVIDIAExternalCareerSite"),
    "Salesforce": workday("salesforce.wd12", "External_Career_Site"),
    "Intel": workday("intel.wd1", "External"),
    "Capital One": workday("capitalone.wd12", "Capital_One"),
    "PayPal": workday("paypal.wd1", "jobs"),
}
