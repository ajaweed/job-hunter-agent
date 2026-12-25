#!/usr/bin/env python3
"""Job-hunter agent.

1. Pulls every open job straight from each company's public ATS feed (Greenhouse, Ashby, Lever):
   exact first-posted dates, direct apply links, posted pay. Free, no API cost.
2. Keeps US postings from the last N days whose titles match SRE / Production / Infra / Platform /
   Security / backend SWE roles.
3. Claude Opus 5.5 scores each one against profile.md (fit, callback odds, why, gaps, clearance).
4. Writes a ranked Markdown report + CSV to reports/, marking postings not seen in earlier runs.

Usage:
    ./run.sh                     # last 7 days
    ./run.sh --max-age 14        # last 2 weeks
    ./run.sh --no-ai             # just the filtered list, no Claude scoring (free)
"""
import argparse
import concurrent.futures as cf
import csv
import datetime as dt
import html
import json
import pathlib
import re
import sys
import urllib.request

import anthropic

import bigtech

ROOT = pathlib.Path(__file__).parent
REPORTS = ROOT / "reports"
SEEN_FILE = ROOT / "seen_jobs.json"
MODEL = "claude-opus-5-5"
BETAS = ["server-side-fallback-2026-07-01"]

# (display name, ATS, board slug, stage, main business is weapons/defense)
COMPANIES = [
    # ---- Pre-IPO / private (hot startups, late-stage) ----
    ("Databricks", "greenhouse", "databricks", "Pre-IPO", False),
    ("Stripe", "greenhouse", "stripe", "Pre-IPO", False),
    ("OpenAI", "ashby", "openai", "Pre-IPO", False),
    ("Anduril", "greenhouse", "andurilindustries", "Pre-IPO", True),
    ("Scale AI", "greenhouse", "scaleai", "Pre-IPO", False),
    ("Ramp", "ashby", "ramp", "Pre-IPO", False),
    ("Plaid", "ashby", "plaid", "Pre-IPO", False),
    ("Notion", "ashby", "notion", "Pre-IPO", False),
    ("Crusoe", "ashby", "crusoe", "Pre-IPO", False),
    ("Discord", "greenhouse", "discord", "Pre-IPO", False),
    ("Brex", "greenhouse", "brex", "Pre-IPO", False),
    ("Chainguard", "greenhouse", "chainguard", "Pre-IPO", False),
    ("Vercel", "greenhouse", "vercel", "Pre-IPO", False),
    ("Linear", "ashby", "linear", "Pre-IPO", False),
    ("ElevenLabs", "ashby", "elevenlabs", "Pre-IPO", False),
    ("Perplexity", "ashby", "perplexity", "Pre-IPO", False),
    ("Harvey", "ashby", "harvey", "Pre-IPO", False),
    ("Sierra", "ashby", "sierra", "Pre-IPO", False),
    ("Cognition", "ashby", "cognition", "Pre-IPO", False),
    ("Replit", "ashby", "replit", "Pre-IPO", False),
    ("Supabase", "ashby", "supabase", "Pre-IPO", False),
    ("PostHog", "ashby", "posthog", "Pre-IPO", False),
    ("Vanta", "ashby", "vanta", "Pre-IPO", False),
    ("Drata", "ashby", "drata", "Pre-IPO", False),
    ("Snyk", "ashby", "snyk", "Pre-IPO", False),
    ("Runway", "ashby", "runway", "Pre-IPO", False),
    ("Character.AI", "ashby", "character", "Pre-IPO", False),
    ("Cohere", "ashby", "cohere", "Pre-IPO", False),
    ("LangChain", "ashby", "langchain", "Pre-IPO", False),
    ("Pinecone", "ashby", "pinecone", "Pre-IPO", False),
    ("Baseten", "ashby", "baseten", "Pre-IPO", False),
    ("Fireworks AI", "ashby", "fireworks", "Pre-IPO", False),
    ("Modal", "ashby", "modal", "Pre-IPO", False),
    ("Lambda", "ashby", "lambda", "Pre-IPO", False),
    ("Deepgram", "ashby", "deepgram", "Pre-IPO", False),
    ("Writer", "ashby", "writer", "Pre-IPO", False),
    ("Decagon", "ashby", "decagon", "Pre-IPO", False),
    ("Attio", "ashby", "attio", "Pre-IPO", False),
    ("1X", "ashby", "1x", "Pre-IPO", False),
    ("Saronic", "ashby", "saronic", "Pre-IPO", True),
    ("Skydio", "ashby", "skydio", "Pre-IPO", True),
    ("SpaceX", "greenhouse", "spacex", "Public", False),
    ("Grafana Labs", "greenhouse", "grafanalabs", "Pre-IPO", False),
    ("Fivetran", "greenhouse", "fivetran", "Pre-IPO", False),
    ("Tailscale", "greenhouse", "tailscale", "Pre-IPO", False),
    ("Glean", "greenhouse", "gleanwork", "Pre-IPO", False),
    ("Verkada", "greenhouse", "verkada", "Pre-IPO", False),
    ("Flexport", "greenhouse", "flexport", "Pre-IPO", False),
    ("Faire", "greenhouse", "faire", "Pre-IPO", False),
    ("Mercury", "greenhouse", "mercury", "Pre-IPO", False),
    ("Nuro", "greenhouse", "nuro", "Pre-IPO", False),
    ("Waymo", "greenhouse", "waymo", "Pre-IPO", False),
    ("Rubrik", "greenhouse", "rubrik", "Public", False),
    ("Airtable", "greenhouse", "airtable", "Pre-IPO", False),
    ("Gusto", "greenhouse", "gusto", "Pre-IPO", False),
    ("Chime", "greenhouse", "chime", "Public", False),
    ("Carta", "greenhouse", "carta", "Pre-IPO", False),
    ("Fireblocks", "greenhouse", "fireblocks", "Pre-IPO", False),
    ("PlanetScale", "greenhouse", "planetscale", "Pre-IPO", False),
    ("Cockroach Labs", "greenhouse", "cockroachlabs", "Pre-IPO", False),
    # ---- Public, top-paying ----
    ("Anthropic", "greenhouse", "anthropic", "Public", False),
    ("Together AI", "greenhouse", "togetherai", "Pre-IPO", False),
    ("Thinking Machines", "ashby", "thinkingmachines", "Pre-IPO", False),
    ("Poolside", "ashby", "poolside", "Pre-IPO", False),
    ("Etched", "ashby", "etched", "Pre-IPO", False),
    ("CoreWeave", "greenhouse", "coreweave", "Public", False),
    ("Figma", "greenhouse", "figma", "Public", False),
    ("Cloudflare", "greenhouse", "cloudflare", "Public", False),
    ("Datadog", "greenhouse", "datadog", "Public", False),
    ("Palantir", "lever", "palantir", "Public", True),
    ("Airbnb", "greenhouse", "airbnb", "Public", False),
    ("Robinhood", "greenhouse", "robinhood", "Public", False),
    ("Samsara", "greenhouse", "samsara", "Public", False),
    ("GitLab", "greenhouse", "gitlab", "Public", False),
    ("MongoDB", "greenhouse", "mongodb", "Public", False),
    ("Affirm", "greenhouse", "affirm", "Public", False),
    ("Reddit", "greenhouse", "reddit", "Public", False),
    ("Pinterest", "greenhouse", "pinterest", "Public", False),
    ("Instacart", "greenhouse", "instacart", "Public", False),
    ("Coinbase", "greenhouse", "coinbase", "Public", False),
    ("Lyft", "greenhouse", "lyft", "Public", False),
    ("Dropbox", "greenhouse", "dropbox", "Public", False),
    ("Twilio", "greenhouse", "twilio", "Public", False),
    ("Okta", "greenhouse", "okta", "Public", False),
    ("Elastic", "greenhouse", "elastic", "Public", False),
    ("Toast", "greenhouse", "toast", "Public", False),
    ("Asana", "greenhouse", "asana", "Public", False),
    ("Zscaler", "greenhouse", "zscaler", "Public", False),
    ("Netskope", "greenhouse", "netskope", "Public", False),
    ("Pure Storage", "greenhouse", "purestorage", "Public", False),
    ("Duolingo", "greenhouse", "duolingo", "Public", False),
    ("Roblox", "greenhouse", "roblox", "Public", False),
    ("Block", "greenhouse", "block", "Public", False),
    ("SoFi", "greenhouse", "sofi", "Public", False),
    # ---- YC top companies (ycombinator.com/top-companies; slugs verified 2026-12-24) ----
    ("Legora", "ashby", "legora", "Pre-IPO", False),
    ("Benchling", "ashby", "benchling", "Pre-IPO", False),
    ("Exa", "ashby", "exa", "Pre-IPO", False),
    ("AfterQuery", "ashby", "afterquery", "Pre-IPO", False),
    ("Kalshi", "greenhouse", "kalshi", "Pre-IPO", False),
    ("Kalshi (Ashby board)", "ashby", "kalshi", "Pre-IPO", False),
    ("Checkr", "greenhouse", "checkr", "Pre-IPO", False),
    ("Astranis", "greenhouse", "astranis", "Pre-IPO", False),
    ("Hightouch", "ashby", "hightouch", "Pre-IPO", False),
    ("Angle Health", "ashby", "anglehealth", "Pre-IPO", False),
    ("Podium", "greenhouse", "podium81", "Pre-IPO", False),
    ("Zip", "ashby", "zip", "Pre-IPO", False),
    ("Onebrief", "ashby", "onebrief", "Pre-IPO", True),
    ("TRM Labs", "ashby", "trm-labs", "Pre-IPO", False),
    ("Nourish", "greenhouse", "usenourish", "Pre-IPO", False),
    ("Hubble Network", "greenhouse", "hubblenetwork", "Pre-IPO", False),
    ("Helion Energy", "ashby", "helion", "Pre-IPO", False),
    ("Stoke Space", "greenhouse", "stokespacetechnologies", "Pre-IPO", False),
    ("Valkai", "ashby", "valkai", "Pre-IPO", False),
    ("Eight Sleep", "ashby", "eightsleep", "Pre-IPO", False),
    ("May Mobility", "greenhouse", "maymobility", "Pre-IPO", False),
    ("Slash", "ashby", "slash-financial", "Pre-IPO", False),
    ("ARQ", "ashby", "arq", "Pre-IPO", False),
    ("HappyRobot", "ashby", "happyrobot.ai", "Pre-IPO", False),
    ("Alpaca", "greenhouse", "alpaca", "Pre-IPO", False),
    ("Substack", "ashby", "substack", "Pre-IPO", False),
    ("Reducto", "ashby", "reducto", "Pre-IPO", False),
    ("OneChronos", "ashby", "onechronos", "Pre-IPO", False),
    ("RADAR", "greenhouse", "radar", "Pre-IPO", False),
    ("Speak", "ashby", "speak", "Pre-IPO", False),
    ("Blacksmith", "ashby", "blacksmith", "Pre-IPO", False),
    ("Avoca", "ashby", "avoca", "Pre-IPO", False),
    ("Firecrawl", "ashby", "firecrawl", "Pre-IPO", False),
    ("Juicebox", "ashby", "juicebox", "Pre-IPO", False),
    ("Candid Health", "ashby", "candidhealth", "Pre-IPO", False),
    ("Outset", "ashby", "outset", "Pre-IPO", False),
    ("Taktile", "ashby", "taktile", "Pre-IPO", False),
    ("Rescale", "ashby", "rescale", "Pre-IPO", False),
    ("Numeral", "ashby", "numeral", "Pre-IPO", False),
    ("Tennr", "ashby", "tennr", "Pre-IPO", False),
    ("Latent", "ashby", "latent", "Pre-IPO", False),
    ("AssemblyAI", "greenhouse", "assemblyai", "Pre-IPO", False),
    ("Infisical", "ashby", "infisical", "Pre-IPO", False),
    ("AtoB", "ashby", "atob", "Pre-IPO", False),
    ("Canary Technologies", "lever", "canarytechnologies", "Pre-IPO", False),
    ("Encord", "ashby", "encord", "Pre-IPO", False),
    ("Bretton AI", "ashby", "brettonai", "Pre-IPO", False),
    ("Greptile", "ashby", "greptile", "Pre-IPO", False),
    ("PermitFlow", "ashby", "permitflow", "Pre-IPO", False),
    ("Astro Mechanica", "ashby", "astro-mechanica", "Pre-IPO", False),
    ("Ollama", "ashby", "ollama", "Pre-IPO", False),
    ("David AI", "ashby", "david-ai", "Pre-IPO", False),
    ("RevenueCat", "ashby", "revenuecat", "Pre-IPO", False),
    ("Intelligence", "ashby", "intelligence", "Pre-IPO", False),
    ("Novig", "ashby", "novig", "Pre-IPO", False),
    ("Curri", "ashby", "curri", "Pre-IPO", False),
    ("Stepful", "ashby", "stepful", "Pre-IPO", False),
    ("Vapi", "ashby", "vapi", "Pre-IPO", False),
    ("Bland AI", "ashby", "bland", "Pre-IPO", False),
    ("Mintlify", "ashby", "mintlify", "Pre-IPO", False),
    ("Atlas", "ashby", "atlas", "Pre-IPO", False),
    ("Sygaldry", "ashby", "sygaldry-technologies", "Pre-IPO", False),
    ("Diode Computers", "ashby", "diode", "Pre-IPO", False),
    ("Campfire", "ashby", "campfire", "Pre-IPO", False),
    ("Solve Intelligence", "ashby", "solveintelligence", "Pre-IPO", False),
    ("Pylon", "ashby", "pylon-labs", "Pre-IPO", False),
    ("Giga", "ashby", "gigaml", "Pre-IPO", False),
    ("Salient", "ashby", "salient", "Pre-IPO", False),
    ("Atum Works", "ashby", "atumworks", "Pre-IPO", False),
    ("Commure/Athelas", "ashby", "commure", "Pre-IPO", False),
    ("DoorDash", "greenhouse", "doordashusa", "Public", False),
    ("Twitch", "greenhouse", "twitch", "Public (Amazon)", False),
    ("Ginkgo Bioworks", "greenhouse", "ginkgobioworks", "Public", False),
    ("BillionToOne", "greenhouse", "billiontoone", "Public", False),
    ("PagerDuty", "greenhouse", "pagerduty", "Public", False),
    ("Weave", "ashby", "weave", "Public", False),
    ("Rigetti Computing", "lever", "rigetti", "Public", False),
    ("Amplitude", "ashby", "amplitude", "Public", False),
    ("Rocket Money (Truebill)", "greenhouse", "truebill", "Public (Rocket)", False),
    ("Oklo", "greenhouse", "oklo", "Public", False),
    ("Rippling", "custom", "", "Pre-IPO", False),
    # ---- Big tech / own career sites (see bigtech.py) ----
    ("Google", "custom", "", "Public", False),
    ("Apple", "custom", "", "Public", False),
    ("Amazon", "custom", "", "Public", False),
    ("Microsoft", "custom", "", "Public", False),
    ("Netflix", "custom", "", "Public", False),
    ("Nvidia", "custom", "", "Public", False),
    ("Salesforce", "custom", "", "Public", False),
    ("Intel", "custom", "", "Public", False),
    ("Capital One", "custom", "", "Public", False),
    ("PayPal", "custom", "", "Public", False),
]

TITLE_INCLUDE = re.compile(
    r"site reliability|\bsre\b|member of (the )?technical staff|technical staff|\bs?mts\b|production engineer|reliability|infrastructure|platform|devops|"
    r"cloud (engineer|operations|security)|security engineer|production security|software engineer|"
    r"backend|back-end|systems engineer|kubernetes|observability|release engineer|deployment", re.I)
TITLE_EXCLUDE = re.compile(
    r"manager|director|head of|\bvp\b|vice president|intern|new grad|university|sales|account|"
    r"solutions? (architect|engineer)|customer|support engineer|recruit|marketing|designer|"
    r"data scientist|research scientist|researcher|principal|distinguished|fellow|android|\bios\b|"
    r"frontend|front-end|front end|mobile|full.?stack|forward deployed|field engineer|technician|"
    r"mechanical|electrical|hardware|firmware|embedded|rf |manufacturing|propulsion|avionics", re.I)
NON_US = re.compile(
    r"canada|toronto|vancouver|montreal|london|united kingdom|\buk\b|ireland|dublin|germany|berlin|munich|"
    r"france|paris|netherlands|amsterdam|spain|madrid|barcelona|portugal|lisbon|poland|warsaw|india|"
    r"bengaluru|bangalore|hyderabad|pune|singapore|japan|tokyo|korea|seoul|australia|sydney|melbourne|"
    r"brazil|são paulo|sao paulo|mexico|costa rica|argentina|israel|tel aviv|switzerland|zurich|sweden|"
    r"stockholm|denmark|copenhagen|serbia|belgrade|romania|estonia|taiwan|china|hong kong|emea|apac|"
    r"latam|europe|uae|dubai|saudi|philippines|vietnam|indonesia|new zealand|italy|milan|austria|"
    r"bogot[aá]|colombia|buenos aires|krak[oó]w|malmö|iasi|czech|prague|finland|norway|belgium|greece|turkey|south africa", re.I)
PAY_RE = re.compile(
    r"\$\s?(\d{2,3}(?:,\d{3})+|\d{5,7}|\d{2,3}(?:\.\d+)?\s?[kK])(?:\s?USD)?\s*(?:-|–|—|to)\s*\$?\s?"
    r"(\d{2,3}(?:,\d{3})+|\d{5,7}|\d{2,3}(?:\.\d+)?\s?[kK])")


def get_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "job-scan/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(s or ""))).strip()


def to_dollars(v: str) -> int:
    v = v.replace(",", "").replace(" ", "")
    return int(float(v[:-1]) * 1000) if v[-1] in "kK" else int(v)


def pay_from_text(text: str) -> str:
    out = []
    for lo, hi in PAY_RE.findall(text):
        a, b = to_dollars(lo), to_dollars(hi)
        if 50_000 <= a <= 1_500_000 and a <= b:
            r = f"${a/1000:.0f}k-${b/1000:.0f}k"
            if r not in out:
                out.append(r)
    return " / ".join(out[:3])


def fetch_company(c, cutoff) -> list[dict]:
    name, ats, slug, stage, defense = c
    jobs = []
    if ats == "custom":
        jobs = bigtech.ADAPTERS[name](cutoff, pay_from_text)
    elif ats == "greenhouse":
        for j in get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true")["jobs"]:
            text = strip_html(j.get("content", ""))
            jobs.append(dict(title=j["title"], location=(j.get("location") or {}).get("name", ""),
                             url=j["absolute_url"], posted=j.get("first_published") or j.get("updated_at"),
                             pay=pay_from_text(text), text=text))
    elif ats == "ashby":
        for j in get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")["jobs"]:
            if not j.get("isListed", True):
                continue
            text = j.get("descriptionPlain") or ""
            comp = (j.get("compensation") or {}).get("compensationTierSummary") or pay_from_text(text)
            locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
            jobs.append(dict(title=j["title"], location="; ".join(l for l in locs if l) + (" (remote)" if j.get("isRemote") else ""),
                             url=j.get("jobUrl") or j.get("applyUrl"), posted=j.get("publishedAt"), pay=comp, text=text))
    elif ats == "lever":
        for j in get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json"):
            text = " ".join([j.get("descriptionPlain", ""), j.get("additionalPlain", "")])
            sr = j.get("salaryRange") or {}
            pay = f"${sr['min']/1000:.0f}k-${sr['max']/1000:.0f}k" if sr.get("min") else pay_from_text(text)
            cats = j.get("categories") or {}
            jobs.append(dict(title=j["text"], location="; ".join(cats.get("allLocations") or [cats.get("location", "")]),
                             url=j["hostedUrl"], posted=dt.datetime.fromtimestamp(j["createdAt"] / 1000, dt.timezone.utc).isoformat(),
                             pay=pay, text=text))
    for j in jobs:
        j.update(company=name, stage=stage, defense=defense)
    return jobs


def posted_date(j) -> dt.date | None:
    try:
        return dt.datetime.fromisoformat(j["posted"].replace("Z", "+00:00")).date()
    except (TypeError, ValueError, AttributeError):
        return None


def is_us(loc: str) -> bool:
    if not loc:
        return True
    parts = re.split(r";|\bor\b|/|\|", loc)
    return any(p.strip() and not NON_US.search(p) for p in parts)


def collect(max_age: int) -> tuple[list[dict], dict]:
    cutoff = dt.date.today() - dt.timedelta(days=max_age)
    stats, found = {}, []
    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        futs = {ex.submit(fetch_company, c, cutoff): c[0] for c in COMPANIES}
        for f in cf.as_completed(futs):
            name = futs[f]
            try:
                jobs = f.result()
            except Exception as e:  # one broken feed shouldn't stop the run
                stats[name] = f"error: {e}"
                continue
            keep = [j for j in jobs
                    if (d := posted_date(j)) and d >= cutoff
                    and TITLE_INCLUDE.search(j["title"]) and not TITLE_EXCLUDE.search(j["title"])
                    and is_us(j["location"])]
            merged = {}
            for j in keep:  # same role listed once per city -> one row with all cities
                k = (j["title"], j["pay"])
                if k in merged:
                    if j["location"] not in merged[k]["location"]:
                        merged[k]["location"] += "; " + j["location"]
                else:
                    merged[k] = j
            stats[name] = f"{len(jobs)} open, {len(merged)} match"
            found += merged.values()
    return found, stats


SCORE_SCHEMA = {
    "type": "object",
    "properties": {"scores": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "id": {"type": "integer"},
            "fit_score": {"type": "integer", "description": "1-10"},
            "callback_odds": {"type": "string", "enum": ["High", "Medium", "Low"]},
            "level": {"type": "string", "description": "e.g. 'Mid', 'Senior (5+ yrs)', 'Staff (8+ yrs)'"},
            "clearance": {"type": "string", "enum": ["None", "Active clearance required", "Clearance preferred"]},
            "why_fit": {"type": "string", "description": "one sentence"},
            "gaps": {"type": "string", "description": "one sentence"},
        },
        "required": ["id", "fit_score", "callback_odds", "level", "clearance", "why_fit", "gaps"],
        "additionalProperties": False}}},
    "required": ["scores"],
    "additionalProperties": False,
}


def score(client, profile: str, jobs: list[dict], batch: int = 25) -> tuple[int, int]:
    tin = tout = 0
    for start in range(0, len(jobs), batch):
        chunk = jobs[start:start + batch]
        listing = "\n\n".join(
            f"[id {start + i}] {j['company']} | {j['title']} | {j['location']} | pay: {j['pay'] or 'not posted'}\n"
            f"{j['text'][:2500]}" for i, j in enumerate(chunk))
        msg = client.beta.messages.create(
            model=MODEL, max_tokens=16000, betas=BETAS, fallbacks="default",
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCORE_SCHEMA}},
            system="You are a blunt, accurate tech recruiter. Score how well each job fits this candidate "
                   "and how likely a recruiter is to call them back, judging years of experience honestly "
                   "from the profile below. Read requirements from the text; "
                   "mark clearance only if the text says so. Write why_fit and gaps addressed to the candidate "
                   "as 'you' (never he/she).\n\nCANDIDATE:\n" + profile,
            messages=[{"role": "user", "content": f"Score every job below, one entry per id.\n\n{listing}"}],
        )
        if msg.stop_reason == "refusal":
            print(f"  batch {start // batch + 1}: declined, left unscored")
            continue
        text = "".join(b.text for b in msg.content if b.type == "text")
        for s in json.loads(text)["scores"]:
            if 0 <= s["id"] < len(jobs):
                jobs[s["id"]].update({k: v for k, v in s.items() if k != "id"})
        tin += msg.usage.input_tokens
        tout += msg.usage.output_tokens
        print(f"  scored {min(start + batch, len(jobs))}/{len(jobs)}")
    return tin, tout


def write_report(jobs: list[dict], seen: set, max_age: int, footer: str) -> pathlib.Path:
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    REPORTS.mkdir(exist_ok=True)
    md = REPORTS / f"jobs_{stamp}.md"
    today = dt.date.today()
    lines = [f"# Job scan {stamp}", "", f"{len(jobs)} postings first published in the last {max_age} days. {footer}", "",
             "| # | New | Fit | Callback | Company | Role | Level | Posted | Location | Posted pay | Stage | Clearance | Defense |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for i, j in enumerate(jobs, 1):
        d = posted_date(j)
        ago = (today - d).days
        lines.append(
            f"| {i} | {'NEW' if j['url'] not in seen else ''} | {j.get('fit_score', '-')}/10 | {j.get('callback_odds', '-')} | "
            f"{j['company']} | [{j['title']}]({j['url']}) | {j.get('level', '')} | {d} ({'today' if ago <= 0 else f'{ago}d ago'}) | "
            f"{j['location'][:60]} | {j['pay'] or 'not posted'} | {j['stage']} | {j.get('clearance', '')} | {'yes' if j['defense'] else ''} |")
    lines += ["", "## Details", ""]
    for i, j in enumerate(jobs, 1):
        if "why_fit" in j:
            lines += [f"**{i}. {j['company']}: {j['title']}** ([apply]({j['url']}))",
                      f"- Why: {j['why_fit']}", f"- Gaps: {j['gaps']}", ""]
    md.write_text("\n".join(lines))
    cols = ["company", "title", "url", "posted", "location", "pay", "stage", "defense",
            "fit_score", "callback_odds", "level", "clearance", "why_fit", "gaps"]
    with open(md.with_suffix(".csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(jobs)
    return md


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-age", type=int, default=7, help="only postings first published in the last N days")
    ap.add_argument("--min-fit", type=int, default=1, help="drop scored postings below this fit score")
    ap.add_argument("--no-ai", action="store_true", help="skip Claude scoring (free)")
    ap.add_argument("--no-defense", action="store_true", help="leave out weapons/defense companies")
    args = ap.parse_args()

    print(f"Pulling job feeds from {len(COMPANIES)} companies (big-tech searches take a few minutes)...")
    jobs, stats = collect(args.max_age)
    for name in sorted(stats):
        print(f"  {name:<12} {stats[name]}")
    if args.no_defense:
        jobs = [j for j in jobs if not j["defense"]]
    print(f"{len(jobs)} matching postings from the last {args.max_age} days.")

    footer = "Source: company job feeds and career-site searches."
    if jobs and not args.no_ai:
        print("Scoring fit with Claude...")
        tin, tout = score(anthropic.Anthropic(), (ROOT / "profile.md").read_text(), jobs)
        footer += f" Scoring: {tin:,} in / {tout:,} out tokens, ~${tin * 4 / 1e6 + tout * 20 / 1e6:.2f}."
        jobs = [j for j in jobs if j.get("fit_score", 10) >= args.min_fit]
    jobs.sort(key=lambda j: (j.get("fit_score", 0), {"High": 2, "Medium": 1, "Low": 0}.get(j.get("callback_odds"), 0),
                             posted_date(j)), reverse=True)

    seen = set(json.loads(SEEN_FILE.read_text())) if SEEN_FILE.exists() else set()
    report = write_report(jobs, seen, args.max_age, footer)
    if not args.no_ai:  # free preview runs don't use up the NEW markers
        SEEN_FILE.write_text(json.dumps(sorted(seen | {j["url"] for j in jobs}), indent=1))

    print(f"\n{footer}\n{len(jobs)} postings -> {report}")
    for j in jobs[:15]:
        print(f"  {j.get('fit_score', '-')!s:>2}/10  {j['company']:<11} {j['title'][:50]:<50} {j['pay'] or ''}")


if __name__ == "__main__":
    try:
        main()
    except TypeError as e:
        if "authentication" not in str(e):
            raise
        sys.exit("No Anthropic credentials. Run `ant auth login` or export ANTHROPIC_API_KEY (or use --no-ai).")
    except anthropic.AuthenticationError:
        sys.exit("Anthropic sign-in expired. Run `ant auth login` (or use --no-ai).")
    except anthropic.RateLimitError as e:
        sys.exit(f"Rate limited: {e}")
    except anthropic.APIStatusError as e:
        sys.exit(f"API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError as e:
        sys.exit(f"Connection error: {e}")
