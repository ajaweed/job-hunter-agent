"""Usage: to_excel.py report.csv out.xlsx [earlier_picks.json]"""
import json, pathlib, re, sys, datetime as dt, pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter as L

src, out = sys.argv[1], sys.argv[2]
d = pd.read_csv(src)
d["posted"] = pd.to_datetime(d["posted"], utc=True, format="ISO8601").dt.tz_localize(None).dt.normalize()

d.loc[d.title.str.contains("starshield", case=False), "defense"] = True  # SpaceX government/military satellites
scan = dt.datetime.strptime(re.search(r"\d{4}-\d{2}-\d{2}", src.split("/")[-1]).group(0), "%Y-%m-%d")

def cat(t):
    t = t.lower()
    if re.search(r"technical staff|\bs?mts\b", t): return "MTS"
    if re.search(r"site reliability|\bsre\b|reliability|production engineer", t): return "SRE / Reliability"
    if re.search(r"security|identity|trust", t): return "Security"
    if re.search(r"infrastructure|platform|cloud|devops|kubernetes|systems|release|deployment|observability", t): return "Infra / Platform"
    return "SWE / Backend"
d["category"] = d["title"].map(cat)

def pay(s):
    if not isinstance(s, str): return (None, None)
    nums = []
    for m in re.finditer(r"\$\s?([\d,.]+)\s*([kK])?", s):
        v = float(m.group(1).replace(",", ""))
        if m.group(2) or v < 1000: v *= 1000
        nums.append(v)
    if not nums: return (None, None)
    return (min(nums[:2]), max(nums[:2]))
d[["pay_min", "pay_max"]] = d["pay"].apply(lambda s: pd.Series(pay(s)))

# Preferred locations: one regex per line in locations.txt; "#" lines describe them in the workbook
LOC_FILE = pathlib.Path(__file__).parent / "locations.txt"
loc_lines = [x.strip() for x in LOC_FILE.read_text().splitlines() if x.strip()] if LOC_FILE.exists() else []
LOC_NOTE = " ".join(x[1:].strip() for x in loc_lines if x.startswith("#")) or "matches in locations.txt (default: remote)"
PREF = re.compile("|".join(x for x in loc_lines if not x.startswith("#")) or "remote", re.I)
d["pref_loc"] = d["location"].fillna("").map(lambda s: "Yes" if PREF.search(s) else "No")
d = d.sort_values(["fit_score", "callback_odds", "posted"], ascending=[False, True, False],
                  key=lambda c: c.map({"High": 0, "Medium": 1, "Low": 2}) if c.name == "callback_odds" else c)

F = "Arial"
hdr_fill = PatternFill("solid", fgColor="1F3864"); hdr_font = Font(name=F, bold=True, color="FFFFFF", size=10)
body = Font(name=F, size=10); link = Font(name=F, size=10, color="0563C1", underline="single")
thin = Border(bottom=Side(style="thin", color="D9D9D9"))

COLS = [("Match (of 10)", 9, "fit_score"), ("Callback", 9, "callback_odds"), ("Company", 15, "company"),
        ("Role", 48, "title"), ("Category", 16, "category"), ("Level", 18, "level"),
        ("Posted", 11, "posted"), ("Location", 30, "location"), ("Preferred Loc", 11, "pref_loc"),
        ("Pay Min ($)", 11, "pay_min"), ("Pay Max ($)", 11, "pay_max"), ("Pay (as posted)", 26, "pay"),
        ("Stage", 9, "stage"), ("Clearance", 12, "clearance"), ("Defense", 8, "defense"),
        ("Why You Fit", 60, "why_fit"), ("Gaps", 60, "gaps"), ("Status", 13, None), ("Notes", 30, None), ("Link", 50, "url")]

def sheet(wb, name, df, tab, master=False):
    ws = wb.create_sheet(name); ws.sheet_properties.tabColor = tab
    for c, (h, w, _) in enumerate(COLS, 1):
        x = ws.cell(1, c, h); x.font = hdr_font; x.fill = hdr_fill
        x.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[L(c)].width = w
    ws.row_dimensions[1].height = 30
    for r, (_, j) in enumerate(df.iterrows(), 2):
        for c, (h, _, k) in enumerate(COLS, 1):
            v = j[k] if k else None
            if k == "defense": v = "Yes" if v is True or v == "True" else ""
            if isinstance(v, float) and pd.isna(v): v = None
            if k == "posted": v = v.to_pydatetime()
            x = ws.cell(r, c, v); x.font = body; x.border = thin
            x.alignment = Alignment(vertical="top", wrap_text=k in ("title", "why_fit", "gaps", "location", "level", "pay"))
            if k == "posted": x.number_format = "mmm d, yyyy"
            if k in ("pay_min", "pay_max"): x.number_format = '$#,##0;;"-"'
            if k in ("fit_score", "callback_odds", "pref_loc", "stage", "defense", "category"):
                x.alignment = Alignment(horizontal="center", vertical="top")
        t = ws.cell(r, 4); t.hyperlink = j["url"]; t.font = link
        u = ws.cell(r, 20); u.hyperlink = j["url"]; u.font = link
        ws.cell(r, 18, "Not applied" if master else f"=IFERROR(INDEX('All Jobs'!$R:$R,MATCH(T{r},'All Jobs'!$T:$T,0)),\"\")").font = body
    n = max(len(df) + 1, 2)  # keep ranges valid when a sheet has no rows
    ws.freeze_panes = "E2"; ws.auto_filter.ref = f"A1:{L(len(COLS))}{n}"
    if not master: ws.cell(1, 18).value = "Status (set in All Jobs)"
    if master: dv = DataValidation(type="list", formula1='"Not applied,Interested,Applied,Interviewing,Offer,Rejected,Skip"', allow_blank=True)
    if master: ws.add_data_validation(dv); dv.add(f"R2:R{max(n,2)}")
    g = lambda c: PatternFill("solid", fgColor=c)
    ws.conditional_formatting.add(f"A2:A{n}", CellIsRule(operator="greaterThanOrEqual", formula=["8"], fill=g("63BE7B"), font=Font(name=F, bold=True)))
    ws.conditional_formatting.add(f"A2:A{n}", CellIsRule(operator="between", formula=["6", "7"], fill=g("C6EFCE")))
    ws.conditional_formatting.add(f"A2:A{n}", CellIsRule(operator="between", formula=["4", "5"], fill=g("FFEB9C")))
    ws.conditional_formatting.add(f"A2:A{n}", CellIsRule(operator="lessThanOrEqual", formula=["3"], fill=g("F4CCCC")))
    for val, col in (("High", "C6EFCE"), ("Medium", "FFEB9C"), ("Low", "F4CCCC")):
        ws.conditional_formatting.add(f"B2:B{n}", CellIsRule(operator="equal", formula=[f'"{val}"'], fill=g(col)))
    for val, col in (("Applied", "BDD7EE"), ("Interviewing", "C6EFCE"), ("Offer", "63BE7B"), ("Rejected", "D9D9D9"), ("Interested", "FFEB9C")):
        ws.conditional_formatting.add(f"R2:R{n}", CellIsRule(operator="equal", formula=[f'"{val}"'], fill=g(col)))
    ws.sheet_view.zoomScale = 110
    return ws

wb = Workbook(); s = wb.active; s.title = "Summary"; s.sheet_properties.tabColor = "1F3864"
sheet(wb, "Top Matches", d[d.fit_score >= 6], "63BE7B")
sheet(wb, "MTS Roles", d[d.category == "MTS"], "8E7CC3")
sheet(wb, "Defense", d[d.defense.astype(str) == "True"], "C55A11")
sheet(wb, "All Jobs", d, "A6A6A6", master=True)
if len(sys.argv) > 3:
    ws = wb.create_sheet("Earlier Picks", 2); ws.sheet_properties.tabColor = "FFC000"
    C = [("Match (of 10)", 9, "score"), ("Company", 17, "company"), ("Role", 48, "title"), ("Location", 34, "location"), ("Pay (as posted)", 28, "pay"),
         ("Asks for", 22, "level"), ("Why You Fit", 48, "why"), ("Gaps", 48, "gaps"), ("Posted", 12, "posted"), ("Status", 13, None), ("Notes", 30, None), ("Link", 50, "url")]
    picks = json.load(open(sys.argv[3]))
    for c, (h, w, k) in enumerate(C, 1):
        x = ws.cell(1, c, h); x.font = hdr_font; x.fill = hdr_fill; x.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[L(c)].width = w
        for i, j in enumerate(picks, 2):
            v = j[k] if k else ("Not applied" if h == "Status" else None)
            if k == "posted": v = dt.datetime.strptime(v, "%Y-%m-%d")
            x = ws.cell(i, c, v or None); x.font = body; x.border = thin; x.alignment = Alignment(vertical="top", wrap_text=k != "url")
            if k == "posted": x.number_format = "mmm d, yyyy"
            if k in ("title", "url"): x.hyperlink = j["url"]; x.font = link
    ws.row_dimensions[1].height = 30; ws.freeze_panes = "D2"; ws.auto_filter.ref = f"A1:{L(len(C))}{len(picks)+1}"
    dv = DataValidation(type="list", formula1='"Not applied,Interested,Applied,Interviewing,Offer,Rejected,Skip"', allow_blank=True)
    ws.add_data_validation(dv); dv.add(f"J2:J{len(picks)+1}")

A = "'All Jobs'"; n = len(d) + 1
s.column_dimensions["A"].width = 30; s.column_dimensions["B"].width = 12; s.column_dimensions["C"].width = 14
s.column_dimensions["D"].width = 4; s.column_dimensions["E"].width = 22; s.column_dimensions["F"].width = 12
s["A1"] = f"Job Scan — {scan:%b %d, %Y}"; s["A1"].font = Font(name=F, size=16, bold=True, color="1F3864")
s["A2"] = f"US postings first published {scan - dt.timedelta(days=7):%b %d} – {scan:%b %d, %Y}. Match score and callback odds are Claude estimates against your resume."
s["A2"].font = Font(name=F, size=9, italic=True, color="595959")
def H(cell, txt):
    s[cell] = txt; s[cell].font = hdr_font; s[cell].fill = hdr_fill
r = 4
H(f"A{r}", "Metric"); H(f"B{r}", "Value")
rows = [("Total postings", f"=COUNTA({A}!C2:C{n})", "0"),
        ("Fit 8+ (strong)", f'=COUNTIF({A}!A2:A{n},">=8")', "0"),
        ("Fit 6–7 (good)", f'=COUNTIFS({A}!A2:A{n},">=6",{A}!A2:A{n},"<=7")', "0"),
        ("High callback odds", f'=COUNTIF({A}!B2:B{n},"High")', "0"),
        ("In preferred locations", f'=COUNTIF({A}!I2:I{n},"Yes")', "0"),
        ("Median posted max pay", f'=IFERROR(MEDIAN({A}!K2:K{n}),0)', '$#,##0'),
        ("Defense jobs", f'=COUNTIF({A}!O2:O{n},"Yes")', "0"),
        ("Applied so far", f'=COUNTIF({A}!R2:R{n},"Applied")+COUNTIF({A}!R2:R{n},"Interviewing")+COUNTIF({A}!R2:R{n},"Offer")', "0")]
for i, (k, f, nf) in enumerate(rows, r + 1):
    s[f"A{i}"] = k; s[f"B{i}"] = f; s[f"B{i}"].number_format = nf
    for c in "AB": s[f"{c}{i}"].font = body; s[f"{c}{i}"].border = thin

r = r + len(rows) + 2
H(f"A{r}", "Category"); H(f"B{r}", "Postings"); H(f"C{r}", "Avg Fit")
for i, c in enumerate(["SRE / Reliability", "Infra / Platform", "Security", "SWE / Backend", "MTS"], r + 1):
    s[f"A{i}"] = c
    s[f"B{i}"] = f'=COUNTIF({A}!E2:E{n},A{i})'
    s[f"C{i}"] = f'=IFERROR(AVERAGEIF({A}!E2:E{n},A{i},{A}!A2:A{n}),0)'; s[f"C{i}"].number_format = "0.0"
    for col in "ABC": s[f"{col}{i}"].font = body; s[f"{col}{i}"].border = thin

# Top companies by count of fit>=6
top = d[d.fit_score >= 6].company.value_counts()
H("E4", "Company (fit 6+)"); H("F4", "Roles")
for i, comp in enumerate(top.index[:20], 5):
    s[f"E{i}"] = comp; s[f"F{i}"] = f'=COUNTIFS({A}!C2:C{n},E{i},{A}!A2:A{n},">=6")'
    s[f"E{i}"].font = body; s[f"F{i}"].font = body; s[f"E{i}"].border = thin; s[f"F{i}"].border = thin

r = max(r + 7, 27)
s[f"A{r}"] = "How to use"; s[f"A{r}"].font = Font(name=F, bold=True, size=11)
notes = ["Role names are clickable apply links. Each sheet has filters and a frozen header.",
         "Status column (R): pick from the dropdown (Interested / Applied / Interviewing / Offer / Rejected / Skip) to track applications; Notes (S) is free text. Set it on 'All Jobs'; the other tabs follow. 'Earlier Picks' has its own Status.",
         "Fit colors: dark green 8+, light green 6–7, yellow 4–5, red ≤3. Pay Min/Max parsed from the posted range (blank = not posted; Amazon/Apple/Microsoft/Workday sites don't post pay).",
         f"Preferred Loc = {LOC_NOTE}. Scores are Claude's estimates — read the posting before applying.",
         "Earlier Picks = older postings recommended separately; those scores are Claude's judgment, not from the scan. Confirm a job is still open before applying."]
for i, t in enumerate(notes, r + 1):
    s[f"A{i}"] = "• " + t; s[f"A{i}"].font = Font(name=F, size=9, color="404040")
s.sheet_view.showGridLines = False
wb.save(out); print("saved", out)
