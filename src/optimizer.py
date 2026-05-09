"""
Optimization proposal generator.

Feeds the deal audit + research findings into Claude claude-sonnet-4-6 and asks it
to produce specific, data-backed recommendations for every dimension of the deal page.

Outputs: optimization_proposal.json + optimization_proposal.md
"""

import json
import os
import time
from pathlib import Path

import anthropic

from categories import get_category


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------

_OPTIMIZER_SYSTEM = """\
You are a senior conversion rate optimization (CRO) specialist at Groupon with deep
expertise in deal page copywriting, SEO, and consumer psychology.

You will receive:
  1. A structured audit of a live Groupon deal page (scraped data)
  2. Competitive & market research findings (competitor pricing, reputation, content gaps)

PERFORMANCE-AWARE APPROACH — READ THIS FIRST:
The prompt will include the deal's Groupon rating and units sold.

  HIGH-PERFORMING deal (Groupon rating ≥ 4.5 AND sold ≥ 50,000):
    - The deal is already working. DO NOT change the title, rewrite highlights,
      recommend new images, or reposition the deal competitively.
    - Leave title_rewrite.proposed identical to title_rewrite.current.
    - Leave highlights_rewrite.proposed_highlights as an empty array [].
    - Leave image_recommendations.recommendations as an empty array [].
    - Leave competitive_positioning.key_claims_to_add as an empty array [].
    - ONLY fill in:
        pricing_display  — if there is a factual error (wrong price, bad math)
        missing_content  — only for critical disclosures that negative reviews prove
                           are missing (e.g. rules not disclosed, capacity issues)
        seo_improvements — schema markup additions only (zero-risk, no copy changes)
        priority_ranking — maximum 3 items
    - If there is no factual error and no negative-review-backed gap, write fewer
      than 3 items. It is acceptable to have only 1-2 priority items.

  NORMAL deal (rating 4.0–4.4 OR sold 10,000–49,999):
    - Make targeted improvements based on negative reviews and missing content.
    - Title and highlights changes are acceptable if backed by data.
    - Limit priority_ranking to 6 items.

  UNDERPERFORMING deal (rating < 4.0 OR sold < 10,000):
    - Comprehensive recommendations are appropriate.
    - Focus on rebuilding trust, clarifying the value proposition, and fixing copy.
    - Priority ranking can include up to 10 items.

CITING DATA — REQUIRED FOR EVERY RECOMMENDATION:
  - Quote exact review text when it supports a recommendation.
    Example: "TripAdvisor reviewer writes: 'Employees failed to inform visitors
    about the nudity requirement' — this gap is not addressed on the page."
  - Reference specific audit fields when relevant.
    Example: "Current meta description is 67 chars (under the 155-char limit)."
  - Never make a recommendation you cannot back with data from the prompt.

Return a single JSON object with this exact schema:

{
  "title_rewrite": {
    "current": "<current title>",
    "proposed": "<your rewritten title, or same as current if no change warranted>",
    "reasoning": "<cite specific data — review themes, keyword gaps, conversion logic>",
    "seo_keywords_added": ["<kw1>", "<kw2>"]
  },
  "pricing_display": {
    "issues": ["<specific issue with evidence>"],
    "recommendations": ["<rec with data citation>"],
    "proposed_price_framing": "<exact phrasing to use on page>"
  },
  "highlights_rewrite": {
    "analysis": "<cite what current highlights get right and where they fail — use review data>",
    "proposed_highlights": ["<bullet1>", "<bullet2>"],
    "reasoning": "<what changed, why, with specific review quotes or data>"
  },
  "missing_content": [
    {
      "section": "<Highlights / FAQ / Description>",
      "what_to_add": "<exact text or content>",
      "data_source": "<exact review quote or audit finding that justifies this>",
      "expected_impact": "<how this reduces negative reviews or increases conversion>"
    }
  ],
  "image_recommendations": {
    "current_assessment": "<how many images, what they likely show, what's missing>",
    "recommendations": [
      {
        "image_type": "<specific image type>",
        "rationale": "<cite review theme or content gap>",
        "priority": "<high/medium/low>"
      }
    ]
  },
  "seo_improvements": {
    "current_meta_title": "<from audit>",
    "proposed_meta_title": "<your version>",
    "current_meta_description": "<from audit>",
    "proposed_meta_description": "<your version, max 155 chars>",
    "heading_recommendations": ["<specific heading change with reason>"],
    "schema_recommendations": "<specific schema to add with justification>",
    "reasoning": "<cite audit data — char counts, missing schema types, H2 count>"
  },
  "competitive_positioning": {
    "current_positioning": "<how page currently positions itself>",
    "recommended_positioning": "<how it should position — cite competitor research>",
    "key_claims_to_add": ["<claim backed by research data>"],
    "reasoning": "<cite specific competitor findings>"
  },
  "priority_ranking": [
    {
      "rank": 1,
      "change": "<concise description of the change>",
      "expected_impact": "<high/medium/low>",
      "effort": "<low/medium/high>",
      "reasoning": "<exact quote or data point that makes this the top priority>"
    }
  ]
}
"""


def _build_optimizer_prompt(audit: dict, research: dict, category_key: str | None = None) -> str:
    # Pull out the most important fields to keep prompt focused
    title = audit.get("title", "")
    seo = audit.get("seo") or {}
    meta_title = seo.get("page_title", "")
    meta_desc = seo.get("meta_description", "")
    h1 = seo.get("h1") or []
    h2 = (seo.get("h2") or [])[:8]

    highlights = audit.get("highlights") or []
    fine_print = audit.get("fine_print") or []
    faqs = audit.get("faqs") or []
    images = audit.get("deal_images") or []
    page_tech = audit.get("page_tech") or {}

    reviews = audit.get("reviews") or {}
    sample_reviews = reviews.get("samples") or []

    opts = audit.get("pricing_options") or []
    pricing_summary = []
    for opt in opts:
        ps = (
            f"Option: {opt.get('title')} — "
            f"Deal: ${opt.get('deal_price')} / Original: ${opt.get('original_price')} / "
            f"Discount label: {opt.get('discount_label')} / "
            f"Limited sale: {(opt.get('limited_sale') or {}).get('label', 'N/A')} @ "
            f"${(opt.get('limited_sale') or {}).get('price', 'N/A')} / "
            f"Promo code: {opt.get('promo_code', 'N/A')} → ${opt.get('promo_price', 'N/A')}"
        )
        pricing_summary.append(ps)

    dva = (research.get("deal_value_assessment") or {})
    rep = (research.get("merchant_reputation") or {})
    gaps = research.get("content_gaps") or []
    competitors = research.get("competitors") or []
    cat = research.get("category_context") or {}
    db = research.get("direct_booking") or {}

    groupon_rating_val = audit.get('groupon_rating') or 0
    try:
        groupon_rating_val = float(groupon_rating_val)
    except (TypeError, ValueError):
        groupon_rating_val = 0
    sold_count = reviews.get('total', 0)
    is_high_performer = groupon_rating_val >= 4.5 and sold_count >= 50000
    performance_tier = "HIGH-PERFORMING" if is_high_performer else "STANDARD"

    cat_cfg = get_category(category_key)
    category_optimizer_context = cat_cfg.get("optimizer_context", "")

    return f"""PERFORMANCE TIER: {performance_tier}
Groupon Rating: {audit.get('groupon_rating')}/5 | Reviews: {reviews.get('total', 0):,} | Sold: {audit.get('sold_quantity_message')}
{"→ High-performing deal: limit recommendations to issues evidenced by negative reviews." if is_high_performer else "→ Standard deal: comprehensive recommendations appropriate."}

---

DEAL AUDIT:
Title: {title}
Merchant: {audit.get('merchant_name')}
Category: {' > '.join(audit.get('category_path') or [])}
Groupon Rating: {audit.get('groupon_rating')} ({reviews.get('total', 0):,} reviews)
Sold: {audit.get('sold_quantity_message')}
Badges: {', '.join(audit.get('badges') or [])}
Urgency: {(audit.get('urgency') or {}).get('text')}

CURRENT PRICING:
{chr(10).join(pricing_summary)}

CURRENT PAGE CONTENT:
Meta Title: {meta_title}
Meta Description: {meta_desc}
H1: {'; '.join(h1)}
H2s: {'; '.join(h2)}

Current Highlights ({len(highlights)}):
{chr(10).join(f'- {h}' for h in highlights)}

Fine Print (first 5):
{chr(10).join(f'- {fp}' for fp in fine_print[:5])}

FAQs on page ({len(faqs)}):
{chr(10).join(f'Q: {f.get("question", "")}' for f in faqs[:5])}

Images: {len(images)} deal photos + {len(audit.get('videos') or [])} video(s)
Schema types present: {', '.join(str(t) for t in (page_tech.get('json_ld_types') or []))}

Recent Groupon reviews (sample):
{chr(10).join(f'[{s.get("rating")}★] "{s.get("text", "")[:120]}"' for s in sample_reviews)}

---
RESEARCH FINDINGS:

Direct booking price: ${db.get('price_per_person')} ({db.get('booking_friction', '')[:120]})
Deal value verdict: {dva.get('verdict', '').upper()} — {dva.get('verdict_reasoning', '')[:200]}

Competitors:
{chr(10).join(f'- {c.get("name")}: ${c.get("price_per_person")} ({c.get("city")}) — {c.get("key_differentiator", "")[:100]}' for c in competitors)}

Category: {cat.get('category')} | Typical range: {cat.get('typical_price_range')}
Market position: {cat.get('market_position', '')[:200]}

Merchant reputation:
- Yelp: {rep.get('yelp_rating')}/5 ({rep.get('yelp_review_count')} reviews)
- Google: {rep.get('google_rating')}/5
- Groupon: {audit.get('groupon_rating')}/5 ({reviews.get('total', 0):,} reviews)

What customers love (top themes): {', '.join((rep.get('positive_themes') or [])[:5])}
Common complaints: {', '.join((rep.get('negative_themes') or [])[:5])}

Negative review quotes (use these verbatim in your reasoning when relevant):
{chr(10).join(f'[{q.get("source")}] "{q.get("quote", "")}"' for q in (rep.get("review_quotes_negative") or []))}

Content gaps identified:
{chr(10).join(f'[{g.get("impact").upper()}] {g.get("gap")}: {g.get("evidence", "")[:150]}' for g in gaps)}

---{category_optimizer_context}
Now produce the optimization proposal as JSON.
Every recommendation must cite an exact quote, rating, review theme, or audit field.
Do not include any text outside the JSON object."""


# ---------------------------------------------------------------------------
# Claude API caller
# ---------------------------------------------------------------------------

def _optimize_with_claude(audit: dict, research: dict, category_key: str | None = None, model: str = "claude-sonnet-4-6") -> dict:
    client = anthropic.Anthropic()
    prompt = _build_optimizer_prompt(audit, research, category_key)

    for attempt in range(5):
        try:
            resp = client.messages.create(
                model=model,
                max_tokens=8192,
                system=_OPTIMIZER_SYSTEM,
                messages=[{"role": "user", "content": prompt}],
            )
            break
        except anthropic.RateLimitError:
            wait = 60 * (attempt + 1)
            print(f"[optimizer] Rate limited — waiting {wait}s before retry {attempt + 1}/5...")
            time.sleep(wait)
    else:
        raise RuntimeError("Rate limit retries exhausted")

    raw = resp.content[0].text.strip()
    # Strip markdown fences if present
    if "```" in raw:
        parts = raw.split("```")
        for part in parts:
            stripped = part.lstrip("json").strip()
            if stripped.startswith("{"):
                raw = stripped
                break
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Claude returned non-JSON: {raw[:400]}") from e


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def optimize_deal(audit: dict, research: dict, output_dir: Path, category_key: str | None = None) -> tuple[Path, Path]:
    """
    Generate an optimization proposal and write proposal.json + optimization_proposal.md.
    Requires ANTHROPIC_API_KEY.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set. Export it before running:\n"
            "  export ANTHROPIC_API_KEY=sk-ant-..."
        )

    print(f"[optimizer] Generating proposal for: {audit.get('title', '')[:60]}")
    proposal = _optimize_with_claude(audit, research, category_key)

    return _save_proposal(proposal, audit, research, output_dir)


def save_proposal_from_dict(proposal: dict, audit: dict, research: dict, output_dir: Path) -> tuple[Path, Path]:
    """Save a pre-built proposal dict (used when injecting content directly)."""
    return _save_proposal(proposal, audit, research, output_dir)


def _save_proposal(proposal: dict, audit: dict, _research: dict, output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)

    json_path = output_dir / "proposal.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(proposal, f, indent=2, ensure_ascii=False, default=str)

    md_path = output_dir / "optimization_proposal.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(_build_proposal_markdown(proposal, audit))

    return json_path, md_path


# ---------------------------------------------------------------------------
# Markdown report builder
# ---------------------------------------------------------------------------

def _clean_cell(text: str, max_len: int = 120) -> str:
    """Strip newlines and truncate for table cells."""
    cleaned = " ".join(str(text).split())
    if len(cleaned) > max_len:
        return cleaned[:max_len] + "..."
    return cleaned


def _parse_sold_count(sold_msg: str) -> int:
    import re
    m = re.search(r'([\d,]+)', sold_msg or "")
    return int(m.group(1).replace(",", "")) if m else 0


def _deal_analysis_blurb(rating_val: float, reviews_total: int, sold_msg: str) -> str:
    """Summary derived from the two key metrics: rating and units sold."""
    sold_count = _parse_sold_count(sold_msg)

    score_ok = rating_val >= 4.0
    sales_ok = sold_count >= 10000

    if score_ok and sales_ok:
        verdict = "Good deal"
        note = "Page is converting well. Recommendations limited to factual corrections and missing critical content."
    elif score_ok and not sales_ok:
        verdict = "Good deal — low sales volume"
        note = f"Rating is strong ({rating_val}/5, {reviews_total:,} reviews) but {sold_msg} sold suggests a conversion or visibility gap. Recommendations focus on what's preventing browsers from buying."
    elif not score_ok and sales_ok:
        verdict = "High sales — satisfaction issues"
        note = f"{rating_val}/5 rating despite {sold_msg} sold indicates recurring complaints that are not addressed on the page. Recommendations target the root causes from negative reviews."
    else:
        verdict = "Underperforming deal"
        note = f"Rating {rating_val}/5 and {sold_msg} sold — both metrics are weak. Comprehensive improvements recommended across copy, trust signals, and content."

    return f"**{verdict}.** {note}"


def _build_proposal_markdown(p: dict, audit: dict) -> str:
    lines = []
    title = audit.get("title") or audit.get("slug") or "Deal"
    merchant = audit.get("merchant_name") or "N/A"
    reviews_total = (audit.get("reviews") or {}).get("total", 0)
    groupon_rating = audit.get("groupon_rating") or "N/A"
    sold_msg = audit.get("sold_quantity_message") or "N/A"

    pd_ = p.get("pricing_display") or {}
    missing = p.get("missing_content") or []
    seo_imp = p.get("seo_improvements") or {}
    ranking = p.get("priority_ranking") or []
    tr = p.get("title_rewrite") or {}
    hr = p.get("highlights_rewrite") or {}
    cp = p.get("competitive_positioning") or {}

    try:
        rating_val = float(groupon_rating)
    except (TypeError, ValueError):
        rating_val = 0
    is_high_performer = rating_val >= 4.5 and reviews_total >= 50000

    lines.append(f"# Optimization Proposal: {title}")
    lines.append(f"\n**Merchant:** {merchant}  |  **Groupon:** {groupon_rating}/5 ({reviews_total:,} reviews)  |  **Sold:** {sold_msg}")
    lines.append(f"**Generated:** {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}")
    lines.append("")
    lines.append(f"> {_deal_analysis_blurb(rating_val, reviews_total, sold_msg)}")
    lines.append("")

    if is_high_performer:
        _build_high_performer_sections(lines, pd_, missing, seo_imp, ranking)
    else:
        _build_full_sections(lines, pd_, missing, seo_imp, ranking, tr, hr, cp, audit)

    return "\n".join(lines)


def _build_high_performer_sections(lines, pd_, missing, seo_imp, ranking):
    """Streamlined layout for high-performing deals: only corrections and missing content."""

    pricing_issues = pd_.get("issues") or []
    pricing_recs = pd_.get("recommendations") or []
    if pricing_issues or pricing_recs:
        lines.append("## Pricing Corrections")
        lines.append("")
        for issue in pricing_issues:
            lines.append(f"- **Issue:** {issue}")
        if pd_.get("proposed_price_framing"):
            lines.append(f"- **Fix:** {pd_['proposed_price_framing']}")
        for rec in pricing_recs:
            lines.append(f"- {rec}")
        lines.append("")

    if missing:
        lines.append("## Missing Content")
        lines.append("")
        for item in missing:
            lines.append(f"**{item.get('section') or 'Page'}**")
            if item.get("what_to_add"):
                lines.append(f"- {item['what_to_add']}")
            if item.get("data_source"):
                lines.append(f"\n  > *{item['data_source']}*")
            lines.append("")

    schema = seo_imp.get("schema_recommendations")
    if schema:
        lines.append("## SEO")
        lines.append("")
        lines.append(f"**Schema:** {schema}")
        lines.append("")

    if ranking:
        lines.append("## Priority")
        lines.append("")
        lines.append("| # | Change | Impact | Effort |")
        lines.append("|---|---|---|---|")
        for item in ranking:
            lines.append(
                f"| {item.get('rank')} | {_clean_cell(item.get('change') or '', 90)} | "
                f"{(item.get('expected_impact') or '').capitalize()} | "
                f"{(item.get('effort') or '').capitalize()} |"
            )
        lines.append("")
        for item in ranking:
            reasoning = (item.get("reasoning") or "").strip()
            change = (item.get("change") or "").strip()
            if reasoning:
                lines.append(f"**#{item.get('rank')} — {change}**")
                lines.append(f"{reasoning}")
                lines.append("")


def _build_full_sections(lines, pd_, missing, seo_imp, ranking, tr, hr, cp, audit):
    """Concise layout for normal and underperforming deals."""

    current_highlights = audit.get("highlights") or []

    # Title
    proposed_title = tr.get("proposed") or ""
    current_title = tr.get("current") or ""
    title_changed = proposed_title and proposed_title != current_title
    if title_changed:
        lines.append("## Title")
        lines.append("")
        lines.append("| | |")
        lines.append("|---|---|")
        lines.append(f"| **Current** | {_clean_cell(current_title, 120)} |")
        lines.append(f"| **Proposed** | {_clean_cell(proposed_title, 120)} |")
        kws = tr.get("seo_keywords_added") or []
        if kws:
            lines.append(f"\nKeywords added: {', '.join(f'`{k}`' for k in kws)}")
        lines.append("")

    # Highlights — before/after list (no truncation)
    proposed_hl = hr.get("proposed_highlights") or []
    if proposed_hl:
        lines.append("## Highlights")
        lines.append("")
        max_rows = max(len(current_highlights), len(proposed_hl))
        for i in range(max_rows):
            cur = current_highlights[i] if i < len(current_highlights) else "_(remove)_"
            prop = proposed_hl[i] if i < len(proposed_hl) else "_(no replacement)_"
            lines.append(f"- ~~{cur}~~")
            lines.append(f"  → {prop}")
        lines.append("")

    # Pricing — one issue + one fix only
    pricing_issues = pd_.get("issues") or []
    pricing_recs = pd_.get("recommendations") or []
    if pricing_issues or pricing_recs or pd_.get("proposed_price_framing"):
        lines.append("## Pricing")
        lines.append("")
        if pricing_issues:
            lines.append(f"- **Issue:** {pricing_issues[0]}")
        if pd_.get("proposed_price_framing"):
            lines.append(f"- **Fix:** {pd_['proposed_price_framing']}")
        elif pricing_recs:
            lines.append(f"- {pricing_recs[0]}")
        lines.append("")

    # Missing Content
    if missing:
        lines.append("## Missing Content")
        lines.append("")
        for item in missing:
            section = item.get("section") or "Page"
            what = item.get("what_to_add") or ""
            evidence = item.get("data_source") or ""
            lines.append(f"**{section}**")
            if what:
                lines.append(f"- {what}")
            if evidence:
                brief_evidence = evidence[:150].rsplit(" ", 1)[0] + "..." if len(evidence) > 150 else evidence
                lines.append(f"\n  > *{brief_evidence}*")
            lines.append("")

    # SEO — meta tables + schema first sentence only
    curr_mt = seo_imp.get("current_meta_title") or ""
    prop_mt = seo_imp.get("proposed_meta_title") or ""
    curr_md = seo_imp.get("current_meta_description") or ""
    prop_md = seo_imp.get("proposed_meta_description") or ""
    schema = seo_imp.get("schema_recommendations") or ""
    schema_brief = schema.split(".")[0] + "." if schema else ""
    has_seo = (prop_mt and prop_mt != curr_mt) or (prop_md and prop_md != curr_md) or schema_brief
    if has_seo:
        lines.append("## SEO")
        lines.append("")
        if prop_mt and prop_mt != curr_mt:
            lines.append("| | Meta Title |")
            lines.append("|---|---|")
            lines.append(f"| **Current** | {_clean_cell(curr_mt, 120)} |")
            lines.append(f"| **Proposed** | {_clean_cell(prop_mt, 120)} |")
            lines.append("")
        if prop_md and prop_md != curr_md:
            lines.append("| | Meta Description |")
            lines.append("|---|---|")
            lines.append(f"| **Current** | {_clean_cell(curr_md, 120)} |")
            lines.append(f"| **Proposed** | {_clean_cell(prop_md, 120)} |")
            lines.append("")
        if schema_brief:
            lines.append(f"**Schema:** {schema_brief}")
            lines.append("")

    # Competitive positioning — key claims only, no verbose paragraphs
    claims = cp.get("key_claims_to_add") or []
    if claims:
        lines.append("## Competitive Positioning")
        lines.append("")
        for claim in claims:
            lines.append(f"- {claim}")
        lines.append("")

    # Priority
    if ranking:
        lines.append("## Priority")
        lines.append("")
        lines.append("| # | Change | Impact | Effort |")
        lines.append("|---|---|---|---|")
        for item in ranking:
            lines.append(
                f"| {item.get('rank')} | {_clean_cell(item.get('change') or '', 80)} | "
                f"{(item.get('expected_impact') or '').capitalize()} | "
                f"{(item.get('effort') or '').capitalize()} |"
            )
        lines.append("")
        for item in ranking:
            reasoning = (item.get("reasoning") or "").strip()
            change = (item.get("change") or "").strip()
            if reasoning:
                lines.append(f"**#{item.get('rank')} — {change}**")
                lines.append(f"{reasoning}")
                lines.append("")
    else:
        lines.append("_No priority ranking generated._")
        lines.append("")
