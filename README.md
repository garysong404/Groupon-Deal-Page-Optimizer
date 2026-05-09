# Groupon Deal Optimization Pipeline

Scrapes Groupon deal pages, researches merchant reputation and competitive pricing, and generates content optimization proposals for each deal.

## How it works

Three sequential stages per deal:

1. **Scrape** — Playwright renders the Groupon page and extracts structured data into `audit.json`
2. **Research** — Claude (via Anthropic API with web search) gathers competitor prices, reviews, and content gaps into `research.json` + `research_report.md`
3. **Optimize** — Claude generates a prioritized content rewrite proposal into `proposal.json` + `optimization_proposal.md`

Output lands in `output/<deal-slug>/` for each deal.

---

## Setup

### 1. Clone and create a virtual environment

```bash
cd Groupon
python3 -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
playwright install chromium
```

### 3. Set your Anthropic API key

```bash
export ANTHROPIC_API_KEY=sk-ant-...
```

The research and optimize stages call the Claude API and will fail without this key.

---

## DuckDB — queryable deal data

All deal outputs are stored in `deals.db` (DuckDB). Five tables are populated automatically:

| Table | Contents |
|---|---|
| `deals` | One row per deal — rating, sold count, verdict, savings %, gap count |
| `pricing_options` | One row per pricing option per deal |
| `content_gaps` | Every research-identified content gap with impact level |
| `priorities` | Every optimization priority with rank, impact, and effort |
| `competitors` | Competitor businesses and prices per deal |

### Load all existing outputs into DuckDB

```bash
python load_db.py              # load output/ → deals.db
python load_db.py --query      # load + run sample queries
```

### Query the database directly

```bash
python -c "
import duckdb
conn = duckdb.connect('deals.db')
print(conn.execute('SELECT slug, groupon_rating, deal_verdict, high_impact_gap_count FROM deals ORDER BY groupon_rating').df())
"
```

The pipeline also writes to `deals.db` automatically after each deal is processed.

---

## Running the pipeline

All commands are run from the repo root (`Groupon/`).

### Process all deals in `deals.txt`

```bash
python src/pipeline.py
```

### Skip stages that already have output files

```bash
python src/pipeline.py --skip-existing
```

### Run a single deal by slug

```bash
python src/pipeline.py --slug king-spa-and-sauna-chicago-35
```

### Stop after scraping (no API calls)

```bash
python src/pipeline.py --scrape-only
```

### Stop after research (skip optimize)

```bash
python src/pipeline.py --research-only
```

### Use a different deals file

```bash
python src/pipeline.py --deals path/to/other-deals.txt
```

---

## Adding deals

Add one Groupon URL per line to `deals.txt`:

```
https://www.groupon.com/deals/some-deal-slug
https://www.groupon.com/deals/another-deal-slug
```

Blank lines and lines not starting with `http` are ignored.

---

## Output structure

Each processed deal produces a directory under `output/`:

```
output/<deal-slug>/
├── audit.json              # Raw scraped deal data (pricing, highlights, reviews, location)
├── audit_summary.md        # Human-readable scrape summary
├── research.json           # Merchant reputation, competitor pricing, content gaps
├── research_report.md      # Narrative research report
├── proposal.json           # Structured optimization proposal
└── optimization_proposal.md  # Final prioritized recommendations
```

---

## Project structure

```
Groupon/
├── deals.txt               # Input: one Groupon URL per line
├── requirements.txt
├── output/                 # Generated output (one subdirectory per deal)
└── src/
    ├── pipeline.py         # Main entry point — orchestrates all three stages
    ├── scraper.py          # Playwright-based Groupon page scraper
    ├── researcher.py       # Claude API: merchant research + research_report.md
    ├── optimizer.py        # Claude API: content proposals + optimization_proposal.md
    └── categories.py       # Deal category detection from breadcrumb paths
```

---

## Requirements

- Python 3.10+
- Chromium (installed via `playwright install chromium`)
- Anthropic API key with access to Claude's web search tool (research and optimize stages)
