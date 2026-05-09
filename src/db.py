"""
DuckDB storage layer for the Groupon deal pipeline.

Schema:
  deals            — one row per deal (core identity + research verdict)
  pricing_options  — one row per pricing option per deal
  content_gaps     — one row per research-identified gap per deal
  priorities       — one row per optimization priority per deal
  competitors      — one row per competitor per deal

Usage:
  from db import init_db, upsert_deal
  conn = init_db("deals.db")
  upsert_deal(conn, audit, research, proposal)
  conn.close()
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

_DDL = """
CREATE TABLE IF NOT EXISTS deals (
    slug                    TEXT PRIMARY KEY,
    url                     TEXT,
    scraped_at              TEXT,
    title                   TEXT,
    merchant_name           TEXT,
    merchant_website        TEXT,
    merchant_rating         DOUBLE,
    merchant_review_total   INTEGER,
    category                TEXT,
    groupon_rating          DOUBLE,
    sold_quantity_message   TEXT,
    badges                  TEXT,
    highlight_count         INTEGER,
    faq_count               INTEGER,
    image_count             INTEGER,
    has_promo_code          BOOLEAN,
    review_total            INTEGER,
    review_rating           DOUBLE,
    one_star_pct            DOUBLE,
    five_star_pct           DOUBLE,
    deal_verdict            TEXT,
    groupon_price           DOUBLE,
    direct_price            DOUBLE,
    actual_savings_pct      DOUBLE,
    competitor_count        INTEGER,
    high_impact_gap_count   INTEGER,
    researched_at           TEXT
);

CREATE TABLE IF NOT EXISTS pricing_options (
    id              TEXT PRIMARY KEY,
    deal_slug       TEXT REFERENCES deals(slug),
    title           TEXT,
    deal_price      DOUBLE,
    original_price  DOUBLE,
    discount_pct    DOUBLE,
    savings         DOUBLE,
    is_sold_out     BOOLEAN,
    promo_code      TEXT,
    promo_price     DOUBLE
);

CREATE TABLE IF NOT EXISTS content_gaps (
    deal_slug   TEXT REFERENCES deals(slug),
    gap         TEXT,
    evidence    TEXT,
    impact      TEXT
);

CREATE TABLE IF NOT EXISTS priorities (
    deal_slug       TEXT REFERENCES deals(slug),
    rank            INTEGER,
    change          TEXT,
    expected_impact TEXT,
    effort          TEXT,
    reasoning       TEXT
);

CREATE TABLE IF NOT EXISTS competitors (
    deal_slug           TEXT REFERENCES deals(slug),
    name                TEXT,
    city                TEXT,
    price_per_person    DOUBLE,
    price_notes         TEXT,
    google_rating       DOUBLE,
    google_review_count INTEGER,
    key_differentiator  TEXT
);
"""


# ---------------------------------------------------------------------------
# Init
# ---------------------------------------------------------------------------

def init_db(db_path: str | Path = "deals.db") -> duckdb.DuckDBPyConnection:
    """Open (or create) the DuckDB database and apply the schema."""
    conn = duckdb.connect(str(db_path))
    conn.execute(_DDL)
    return conn


# ---------------------------------------------------------------------------
# Upsert helpers
# ---------------------------------------------------------------------------

def _safe(val: Any, default=None):
    """Return val if truthy, else default."""
    return val if val is not None else default


def upsert_deal(
    conn: duckdb.DuckDBPyConnection,
    audit: dict,
    research: dict | None = None,
    proposal: dict | None = None,
) -> None:
    """Insert or replace all rows for one deal."""
    slug = audit.get("slug", "")
    if not slug:
        return

    research = research or {}
    proposal = proposal or {}

    # ---- deals row ----
    reviews = audit.get("reviews") or {}
    dist = reviews.get("distribution") or {}
    one_star = (dist.get("_1") or {}).get("percentage", 0)
    five_star = (dist.get("_5") or {}).get("percentage", 0)
    highlights = audit.get("highlights") or []
    faqs = audit.get("faqs") or []
    imgs = audit.get("deal_images") or []
    pricing = audit.get("pricing_options") or []
    badges = audit.get("badges") or []
    has_promo = any(opt.get("promo_code") for opt in pricing)

    dva = research.get("deal_value_assessment") or {}
    gaps = research.get("content_gaps") or []
    competitors = research.get("competitors") or []
    high_impact = sum(1 for g in gaps if g.get("impact") == "high")

    conn.execute("DELETE FROM deals WHERE slug = ?", [slug])
    conn.execute(
        """
        INSERT INTO deals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        [
            slug,
            audit.get("url", ""),
            audit.get("scraped_at", ""),
            audit.get("title", ""),
            audit.get("merchant_name", ""),
            audit.get("merchant_website", ""),
            _safe(audit.get("merchant_rating")),
            _safe(audit.get("merchant_review_total")),
            " > ".join(audit.get("category_path") or []),
            _safe(audit.get("groupon_rating")),
            audit.get("sold_quantity_message", ""),
            json.dumps(badges),
            len(highlights),
            len(faqs),
            len(imgs),
            has_promo,
            reviews.get("total", 0),
            _safe(reviews.get("rating")),
            one_star,
            five_star,
            dva.get("verdict", ""),
            _safe(dva.get("groupon_price")),
            _safe(dva.get("direct_price")),
            _safe(dva.get("actual_savings_pct")),
            len(competitors),
            high_impact,
            research.get("researched_at", ""),
        ],
    )

    # ---- pricing_options rows ----
    conn.execute("DELETE FROM pricing_options WHERE deal_slug = ?", [slug])
    for opt in pricing:
        opt_id = opt.get("id") or f"{slug}_{opt.get('title', '')[:20]}"
        conn.execute(
            "INSERT OR IGNORE INTO pricing_options VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                opt_id,
                slug,
                opt.get("title", ""),
                _safe(opt.get("deal_price")),
                _safe(opt.get("original_price")),
                _safe(opt.get("discount_pct")),
                _safe(opt.get("savings")),
                bool(opt.get("is_sold_out")),
                opt.get("promo_code", ""),
                _safe(opt.get("promo_price")),
            ],
        )

    # ---- content_gaps rows ----
    conn.execute("DELETE FROM content_gaps WHERE deal_slug = ?", [slug])
    for gap in gaps:
        conn.execute(
            "INSERT INTO content_gaps VALUES (?,?,?,?)",
            [slug, gap.get("gap", ""), gap.get("evidence", ""), gap.get("impact", "")],
        )

    # ---- priorities rows ----
    prios = proposal.get("priority_ranking") or []
    conn.execute("DELETE FROM priorities WHERE deal_slug = ?", [slug])
    for p in prios:
        conn.execute(
            "INSERT INTO priorities VALUES (?,?,?,?,?,?)",
            [
                slug,
                _safe(p.get("rank")),
                p.get("change", ""),
                p.get("expected_impact", ""),
                p.get("effort", ""),
                p.get("reasoning", ""),
            ],
        )

    # ---- competitors rows ----
    conn.execute("DELETE FROM competitors WHERE deal_slug = ?", [slug])
    for c in competitors:
        conn.execute(
            "INSERT INTO competitors VALUES (?,?,?,?,?,?,?,?)",
            [
                slug,
                c.get("name", ""),
                c.get("city", ""),
                _safe(c.get("price_per_person")),
                c.get("price_notes", ""),
                _safe(c.get("google_rating")),
                _safe(c.get("google_review_count")),
                c.get("key_differentiator", ""),
            ],
        )


# ---------------------------------------------------------------------------
# Bulk loader
# ---------------------------------------------------------------------------

def load_all_deals(
    output_root: str | Path = "output",
    db_path: str | Path = "deals.db",
) -> duckdb.DuckDBPyConnection:
    """
    Scan output/ for every deal folder and load audit + research + proposal
    into DuckDB. Returns the open connection.
    """
    output_root = Path(output_root)
    conn = init_db(db_path)
    loaded = 0
    skipped = 0

    for deal_dir in sorted(output_root.iterdir()):
        if not deal_dir.is_dir():
            continue
        audit_path = deal_dir / "audit.json"
        if not audit_path.exists():
            skipped += 1
            continue
        try:
            audit = json.loads(audit_path.read_text())
            research_path = deal_dir / "research.json"
            research = json.loads(research_path.read_text()) if research_path.exists() else {}
            proposal_path = deal_dir / "proposal.json"
            proposal = json.loads(proposal_path.read_text()) if proposal_path.exists() else {}
            upsert_deal(conn, audit, research, proposal)
            loaded += 1
            print(f"[db] Loaded: {deal_dir.name}")
        except Exception as exc:
            print(f"[db] ERROR loading {deal_dir.name}: {exc}")
            skipped += 1

    print(f"\n[db] Done — {loaded} deals loaded, {skipped} skipped → {db_path}")
    return conn
