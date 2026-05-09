"""
Batch pipeline: scrape → research → optimize for every URL in deals.txt.

Usage:
    python pipeline.py                         # run all three stages on all deals
    python pipeline.py --skip-existing         # skip any stage whose output file exists
    python pipeline.py --scrape-only           # stop after scraping
    python pipeline.py --research-only         # stop after research (skips optimize)
    python pipeline.py --deals path/to/file    # use a different URL list
    python pipeline.py --slug king-spa-and-sauna-chicago-35  # single deal
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path
from urllib.parse import urlparse

# Add src/ to path so sibling modules resolve when running from repo root
sys.path.insert(0, str(Path(__file__).parent))

from categories import detect_category_key
from scraper import scrape_deal, save_audit
from researcher import research_deal
from optimizer import optimize_deal
from db import init_db, upsert_deal


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _slug_from_url(url: str) -> str:
    return urlparse(url).path.strip("/").split("/")[-1]


def _read_urls(deals_file: Path) -> list[str]:
    urls = []
    for line in deals_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("http"):
            urls.append(line)
    return urls


def _load_json(path: Path) -> dict | None:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
    return None


# ---------------------------------------------------------------------------
# Per-deal runner
# ---------------------------------------------------------------------------

def run_deal(url: str, output_root: Path, skip_existing: bool, scrape_only: bool, research_only: bool, db_conn=None) -> bool:
    """
    Run the full pipeline for one deal URL.
    Returns True on success, False on error.
    """
    slug = _slug_from_url(url)
    output_dir = output_root / slug

    print(f"\n{'=' * 60}")
    print(f"[pipeline] {slug}")
    print(f"{'=' * 60}")

    # ------------------------------------------------------------------ #
    # Stage 1: Scrape                                                      #
    # ------------------------------------------------------------------ #
    audit_path = output_dir / "audit.json"
    audit = _load_json(audit_path) if skip_existing else None

    if audit is None:
        try:
            audit = scrape_deal(url)
            save_audit(audit, output_dir)
            print(f"[pipeline] Scraped → {audit_path}")
        except Exception:
            print(f"[pipeline] ERROR scraping {slug}:")
            traceback.print_exc()
            return False
    else:
        print(f"[pipeline] Skipping scrape (audit.json exists)")

    if scrape_only:
        return True

    # Detect category from scraped path
    category_path = audit.get("category_path") or []
    category_key = detect_category_key(category_path)
    print(f"[pipeline] Category: {category_key} (from {category_path})")

    # ------------------------------------------------------------------ #
    # Stage 2: Research                                                    #
    # ------------------------------------------------------------------ #
    research_path = output_dir / "research.json"
    research = _load_json(research_path) if skip_existing else None

    if research is None:
        try:
            research_deal(audit, output_dir, category_key)
            research = _load_json(research_path)
            print(f"[pipeline] Researched → {research_path}")
        except Exception:
            print(f"[pipeline] ERROR researching {slug}:")
            traceback.print_exc()
            return False
    else:
        print(f"[pipeline] Skipping research (research.json exists)")

    if research_only:
        return True

    # ------------------------------------------------------------------ #
    # Stage 3: Optimize                                                    #
    # ------------------------------------------------------------------ #
    proposal_path = output_dir / "proposal.json"
    if skip_existing and proposal_path.exists():
        print(f"[pipeline] Skipping optimize (proposal.json exists)")
        return True

    try:
        optimize_deal(audit, research, output_dir, category_key)
        print(f"[pipeline] Optimized → {proposal_path}")
    except Exception:
        print(f"[pipeline] ERROR optimizing {slug}:")
        traceback.print_exc()
        return False

    # ------------------------------------------------------------------ #
    # Stage 4: Persist to DuckDB                                           #
    # ------------------------------------------------------------------ #
    if db_conn is not None:
        try:
            proposal = _load_json(proposal_path) or {}
            upsert_deal(db_conn, audit, research, proposal)
            print(f"[pipeline] Saved to DuckDB → {slug}")
        except Exception:
            print(f"[pipeline] WARNING: DuckDB upsert failed for {slug}:")
            traceback.print_exc()

    return True


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    repo_root = Path(__file__).parent.parent
    default_deals = repo_root / "deals.txt"
    default_output = repo_root / "output"

    parser = argparse.ArgumentParser(description="Groupon deal optimization pipeline")
    parser.add_argument("--deals", type=Path, default=default_deals, help="Path to deals.txt")
    parser.add_argument("--output", type=Path, default=default_output, help="Output root directory")
    parser.add_argument("--skip-existing", action="store_true", help="Skip stages whose output files already exist")
    parser.add_argument("--scrape-only", action="store_true", help="Stop after scraping")
    parser.add_argument("--research-only", action="store_true", help="Stop after research")
    parser.add_argument("--slug", type=str, default=None, help="Run only one deal by slug or full URL")
    args = parser.parse_args()

    if args.slug:
        slug = args.slug if not args.slug.startswith("http") else _slug_from_url(args.slug)
        urls = [u for u in _read_urls(args.deals) if _slug_from_url(u) == slug]
        if not urls:
            # Construct a minimal URL if slug provided directly
            urls = [f"https://www.groupon.com/deals/{slug}"]
    else:
        urls = _read_urls(args.deals)

    if not urls:
        print(f"[pipeline] No URLs found in {args.deals}")
        sys.exit(1)

    print(f"[pipeline] Processing {len(urls)} deal(s)")

    db_path = repo_root / "deals.db"
    db_conn = init_db(db_path)
    print(f"[pipeline] DuckDB initialized → {db_path}")

    import time as _time
    results = {"ok": [], "failed": []}
    for i, url in enumerate(urls):
        slug = _slug_from_url(url)
        ok = run_deal(url, args.output, args.skip_existing, args.scrape_only, args.research_only, db_conn)
        (results["ok"] if ok else results["failed"]).append(slug)
        # Pause between deals to avoid rate limits (skip after last deal)
        if i < len(urls) - 1 and not args.scrape_only:
            print(f"[pipeline] Pausing 60s before next deal...")
            _time.sleep(60)

    print(f"\n{'=' * 60}")
    print(f"[pipeline] Done — {len(results['ok'])} succeeded, {len(results['failed'])} failed")
    if results["failed"]:
        print(f"[pipeline] Failed: {', '.join(results['failed'])}")
        sys.exit(1)


if __name__ == "__main__":
    main()
