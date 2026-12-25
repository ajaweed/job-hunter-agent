# Job Hunter Agent

Pulls recent SRE, infrastructure, platform, security and backend postings straight from company job
feeds, scores each one against your profile with Claude, and writes a ranked report.

## How it works

1. **Collect**: reads public job feeds (Greenhouse, Ashby, Lever) in `agent.py`, plus companies with
   their own career sites through the adapters in `bigtech.py`.
2. **Filter**: keeps US postings from the last 7 days whose titles match the target roles.
3. **Score**: Claude rates fit (1-10), callback odds, level and clearance needs, with a one-line reason and gaps.
4. **Report**: writes Markdown and CSV to `reports/`, marking postings not seen in earlier scored runs.
5. **Excel (optional)**: `to_excel.py` turns the CSV into a workbook with an application tracker.

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp profile.example.md profile.md   # then fill it in
export ANTHROPIC_API_KEY=...       # not needed with --no-ai
```

Optional: `cp locations.example.txt locations.txt` and list your preferred locations for the Excel workbook.

## Usage

```sh
./run.sh                  # last 7 days, scored
./run.sh --max-age 14     # last 2 weeks
./run.sh --min-fit 6      # drop postings scored below 6
./run.sh --no-defense     # leave out weapons/defense companies
./run.sh --no-ai          # filtered list only, no API cost

.venv/bin/python to_excel.py reports/jobs_YYYY-MM-DD_HHMM.csv Job_Scan.xlsx
```

Scoring uses the paid Claude API. One run of 309 postings cost about $1.85; each report shows its own estimate.

## Files

| File | Purpose |
|---|---|
| `agent.py` | Company list, filters, scoring, reports |
| `bigtech.py` | Adapters for companies with their own career sites |
| `to_excel.py` | CSV to Excel workbook |
| `profile.example.md` | Template for your private `profile.md` |
| `locations.example.txt` | Template for your private `locations.txt` |

`profile.md`, `locations.txt`, `reports/` and `seen_jobs.json` are gitignored because they hold personal data.

## License

[MIT](LICENSE)
