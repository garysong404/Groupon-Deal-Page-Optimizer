"""
Standalone script to load all existing deal outputs into DuckDB.

Usage:
    python load_db.py               # loads output/ → deals.db
    python load_db.py --query       # loads then runs sample queries
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))
from db import load_all_deals


def main() -> None:
    parser = argparse.ArgumentParser(description="Load all deal outputs into DuckDB")
    parser.add_argument("--output", type=Path, default=Path("output"), help="Output root directory")
    parser.add_argument("--db", type=Path, default=Path("deals.db"), help="DuckDB file path")
    parser.add_argument("--query", action="store_true", help="Run sample queries after loading")
    args = parser.parse_args()

    conn = load_all_deals(args.output, args.db)

    if args.query:
        print("\n" + "=" * 60)
        print("SAMPLE QUERIES")
        print("=" * 60)

        print("\n-- All deals: rating, sold count, verdict --")
        print(conn.execute("""
            SELECT slug, merchant_name, groupon_rating, sold_quantity_message,
                   deal_verdict, actual_savings_pct, high_impact_gap_count
            FROM deals
            ORDER BY groupon_rating DESC NULLS LAST
        """).df().to_string(index=False))

        print("\n-- Top priority changes across all deals --")
        print(conn.execute("""
            SELECT p.deal_slug, p.rank, p.change, p.expected_impact
            FROM priorities p
            WHERE p.rank = 1
            ORDER BY p.deal_slug
        """).df().to_string(index=False))

        print("\n-- High-impact content gaps --")
        print(conn.execute("""
            SELECT deal_slug, gap, impact
            FROM content_gaps
            WHERE impact = 'high'
            ORDER BY deal_slug
        """).df().to_string(index=False))

        print("\n-- Deals with lowest ratings --")
        print(conn.execute("""
            SELECT slug, merchant_name, groupon_rating, one_star_pct, deal_verdict
            FROM deals
            ORDER BY groupon_rating ASC NULLS LAST
            LIMIT 5
        """).df().to_string(index=False))

    conn.close()


if __name__ == "__main__":
    main()
