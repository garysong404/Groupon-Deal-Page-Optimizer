"""
Competitive & market research module.

Uses Claude claude-sonnet-4-6 with the web_search tool to research each deal's:
  1. Competitor pricing in the same city / category
  2. Merchant reputation (Yelp, Google, TripAdvisor)
  3. Deal value assessment (Groupon vs. direct booking vs. competitors)
  4. Category context (typical discount ranges)
  5. Content gaps (what buyers need that the page doesn't provide)

Outputs: research.json + research_report.md
"""

import json
import os
import time
from pathlib import Path

import anthropic

from categories import get_category


# ---------------------------------------------------------------------------
# Research prompts
# ---------------------------------------------------------------------------

_RESEARCH_SYSTEM = """\
You are a market research analyst for Groupon. Research each deal across exactly these
five areas. Use web_search for every claim — do not guess or invent data.

AREA 1 — COMPETITOR PRICING
Find 2-3 businesses in the same city offering the same or similar service.
For each competitor you MUST look up:
  - Their current price (search their website or Yelp listing)
  - Their Yelp rating AND number of Yelp reviews (search "business name yelp")
  - Their Google rating AND number of Google reviews (search "business name google reviews")
If a competitor has no Yelp or Google listing, record null and note why.
Prefer local competitors (same city). Only use out-of-market comparisons if no local
equivalent exists, and label them clearly as out-of-market.

AREA 2 — MERCHANT REPUTATION
Look up the deal merchant on Yelp, Google, and TripAdvisor.
Record exact ratings and review counts from each platform.
Summarize the top positive and negative themes from reviews.
Quote 2 positive and 2 negative reviews verbatim with their source platform.

AREA 3 — DEAL VALUE ASSESSMENT
Compare the Groupon price to: (a) direct booking on the merchant website,
(b) the cheapest local competitor price, and (c) any competitor Groupon/coupon deals.
Calculate actual savings percentage vs. direct booking.
Give a verdict as a short descriptive phrase (3-8 words, e.g. "Competitive during active sale periods", "Strong value vs. direct booking", "Marginal savings over direct price").

AREA 4 — CATEGORY CONTEXT
What is the typical price range for this category in this city?
What is the typical Groupon discount range for this category (e.g. 20-40% off)?
How does this deal's discount and price compare to the category norm?

AREA 5 — CONTENT GAPS
Based on what customers ask about and complain about in reviews (vs. what the deal page
currently says), identify 4-6 pieces of information that are missing or buried that
buyers would want before purchasing. Rate each gap: high / medium / low impact.

Return a single JSON object with these exact keys:
{
  "direct_booking": {
    "price_per_person": <number or null>,
    "source_url": "<url>",
    "notes": "<caveats, bundle deals, add-on fees>",
    "booking_friction": "<reservations required? walk-in only? online booking available?>"
  },
  "competitors": [
    {
      "name": "<business name>",
      "city": "<city, state>",
      "price_per_person": <number or null>,
      "price_notes": "<weekday vs weekend, membership vs walk-in, etc.>",
      "yelp_rating": <number or null>,
      "yelp_review_count": <number or null>,
      "google_rating": <number or null>,
      "google_review_count": <number or null>,
      "source_url": "<url>",
      "distance_from_subject": "<e.g. 3 miles or 'out-of-market'>",
      "key_differentiator": "<what makes this place different from the deal merchant>"
    }
  ],
  "merchant_reputation": {
    "yelp_rating": <number or null>,
    "yelp_review_count": <number or null>,
    "google_rating": <number or null>,
    "google_review_count": <number or null>,
    "tripadvisor_rating": <number or null>,
    "tripadvisor_review_count": <number or null>,
    "positive_themes": ["<theme1>", "<theme2>", ...],
    "negative_themes": ["<theme1>", "<theme2>", ...],
    "review_quotes_positive": [{"source": "<platform>", "quote": "<verbatim>"}],
    "review_quotes_negative": [{"source": "<platform>", "quote": "<verbatim>"}]
  },
  "deal_value_assessment": {
    "groupon_price": <number>,
    "direct_price": <number or null>,
    "actual_savings_dollars": <number or null>,
    "actual_savings_pct": <number or null>,
    "groupon_displayed_discount": "<e.g. -22%>",
    "verdict": "<excellent/good/fair/poor>",
    "verdict_reasoning": "<2-3 sentence explanation citing specific prices>",
    "best_competitor_price": <number or null>,
    "groupon_vs_competitor": "<how does groupon compare to cheapest local competitor?>"
  },
  "category_context": {
    "category": "<e.g. Korean day spa>",
    "typical_price_range": "<e.g. $45-$80 per person>",
    "typical_groupon_discount": "<e.g. 20-40% off>",
    "market_position": "<how does this deal position vs. category norms in this city?>",
    "notes": "<any other relevant context>"
  },
  "content_gaps": [
    {
      "gap": "<what is missing from the deal page>",
      "evidence": "<cite a review quote or search finding that shows buyers need this>",
      "impact": "<high/medium/low>"
    }
  ],
  "sources": [
    {"title": "<source name>", "url": "<url>"}
  ]
}
"""


def _build_research_prompt(audit: dict, category_key: str | None = None) -> str:
    merchant = audit.get("merchant_name", "")
    category = " > ".join(audit.get("category_path") or [])
    location = audit.get("location", {})
    city = location.get("name") or location.get("city") or ""
    state = location.get("state", "")
    website = audit.get("merchant_website", "")
    opts = audit.get("pricing_options") or []
    groupon_price = opts[0].get("deal_price") if opts else None
    orig_price = opts[0].get("original_price") if opts else None
    discount_label = opts[0].get("discount_label", "") if opts else ""
    highlights = audit.get("highlights") or []
    fine_print = audit.get("fine_print") or []
    faqs = audit.get("faqs") or []

    cat_cfg = get_category(category_key)
    category_research_task = cat_cfg.get("research_task", "")

    return f"""Research this Groupon deal. Use web_search for every task below. Make at least 6 searches.

DEAL:
- Merchant: {merchant}
- Category: {category}
- City: {city}, {state}
- Merchant website: {website}
- Groupon price: ${groupon_price} (listed original: ${orig_price}, discount label: {discount_label})
- Page highlights: {json.dumps(highlights[:5])}
- FAQs on page: {json.dumps([f.get('question', '') for f in (faqs or [])][:4])}

REQUIRED SEARCHES (do all of these):

1. DIRECT BOOKING PRICE
   Search: "{merchant} admission price {time.strftime('%Y')}" and visit {website}
   Find the current walk-in or direct booking price. Note any bundle deals or add-on fees.

2. COMPETITOR PRICING (same city — {city}, {state})
   Search: "{category.split('>')[-1].strip()} near {city} {state}" on Yelp and Google
   Find 2-3 local businesses offering the same service. For each one:
   - Get their price (check their website or Yelp listing)
   - Search "[business name] yelp" → record rating and review count
   - Search "[business name] google reviews" → record rating and review count

3. MERCHANT REPUTATION
   Search: "{merchant} yelp" → record rating and review count
   Search: "{merchant} google reviews" → record rating and review count
   Search: "{merchant} reviews" → find 2 positive and 2 negative verbatim quotes

4. CATEGORY CONTEXT
   Search: "average price {category.split('>')[-1].strip()} {city}" or "{category.split('>')[-1].strip()} groupon discount"
   Find typical price range and typical Groupon discount % for this category.

5. CONTENT GAPS
   Based on review complaints vs. the deal page content below, identify what buyers want to
   know before purchasing that the page doesn't clearly show.
   Fine print: {json.dumps(fine_print[:3])}
{category_research_task}
Return ONLY valid JSON matching the schema in your system prompt. No markdown, no preamble."""


# ---------------------------------------------------------------------------
# Claude API caller with web search
# ---------------------------------------------------------------------------

def _extract_json_from_blocks(text_blocks) -> dict | None:
    """Try to find and parse a JSON object from a list of text content blocks."""
    import re
    candidates = [b.text for b in reversed(text_blocks)]
    for text in candidates:
        # Try the whole block first
        raw = text.strip()
        # Strip markdown fences
        if "```" in raw:
            for part in raw.split("```"):
                stripped = part.lstrip("json").strip()
                if stripped.startswith("{"):
                    raw = stripped
                    break
        if raw.startswith("{"):
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                pass
        # Try to extract the largest {...} block via regex
        matches = re.findall(r'\{[\s\S]*\}', text)
        for m in reversed(matches):
            try:
                return json.loads(m)
            except json.JSONDecodeError:
                pass
    return None


def _research_with_claude(audit: dict, category_key: str | None = None, model: str = "claude-sonnet-4-6") -> dict:
    """
    Call Claude with the web_search tool until it returns a final JSON block.
    Handles the tool_use / end_turn loop automatically.
    """
    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": _build_research_prompt(audit, category_key)}]

    tools = [
        {
            "type": "web_search_20250305",
            "name": "web_search",
            "max_uses": 8,
        }
    ]

    for iteration in range(15):
        # Retry loop for rate limit errors
        for attempt in range(5):
            try:
                resp = client.messages.create(
                    model=model,
                    max_tokens=8192,
                    system=_RESEARCH_SYSTEM,
                    tools=tools,
                    messages=messages,
                    extra_headers={"anthropic-beta": "web-search-2025-03-05"},
                )
                break
            except anthropic.RateLimitError:
                wait = 60 * (attempt + 1)
                print(f"[researcher] Rate limited — waiting {wait}s before retry {attempt + 1}/5...")
                time.sleep(wait)
        else:
            raise RuntimeError("Rate limit retries exhausted")

        text_blocks = [b for b in resp.content if b.type == "text"]
        tool_blocks = [b for b in resp.content if b.type == "tool_use"]

        if resp.stop_reason == "end_turn" and text_blocks:
            # Try every text block (last first) for a valid JSON object
            parsed = _extract_json_from_blocks(text_blocks)
            if parsed is not None:
                return parsed
            # Claude wrote text but no JSON — ask it to produce JSON now
            print(f"[researcher] No JSON in response, requesting JSON output...")
            messages.append({"role": "assistant", "content": resp.content})
            messages.append({"role": "user", "content": "Now return ONLY the JSON object described in the system prompt. No markdown, no text outside the JSON."})
            continue

        if resp.stop_reason == "tool_use":
            messages.append({"role": "assistant", "content": resp.content})
            tool_results = [
                {
                    "type": "tool_result",
                    "tool_use_id": tb.id,
                    "content": "Search results received.",
                }
                for tb in tool_blocks
            ]
            if tool_results:
                messages.append({"role": "user", "content": tool_results})
            print(f"[researcher] Search iteration {iteration + 1}...")
            continue

        break

    raise RuntimeError("Research loop ended without a final JSON response from Claude")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def research_deal(audit: dict, output_dir: Path, category_key: str | None = None) -> tuple[Path, Path]:
    """
    Research a deal and write research.json + research_report.md.
    Requires ANTHROPIC_API_KEY to be set in the environment.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set. Export it before running:\n"
            "  export ANTHROPIC_API_KEY=sk-ant-..."
        )

    print(f"[researcher] Researching: {audit.get('title', '')[:60]}")
    findings = _research_with_claude(audit, category_key)

    opts = audit.get("pricing_options") or []
    research = {
        "deal_slug": audit.get("slug"),
        "researched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "_groupon_price_used": opts[0].get("deal_price") if opts else None,
        "_limited_sale_price": (opts[0].get("limited_sale") or {}).get("price") if opts else None,
        "_groupon_original_price": opts[0].get("original_price") if opts else None,
        **findings,
    }

    return _save_research(research, audit, output_dir)


def save_research_from_dict(research_data: dict, audit: dict, output_dir: Path) -> tuple[Path, Path]:
    """Save pre-built research data directly (used when injecting findings from an external source)."""
    return _save_research(research_data, audit, output_dir)


def _save_research(research: dict, audit: dict, output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)

    json_path = output_dir / "research.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(research, f, indent=2, ensure_ascii=False, default=str)

    md_path = output_dir / "research_report.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(_build_research_markdown(research, audit))

    return json_path, md_path


# ---------------------------------------------------------------------------
# Markdown report builder
# ---------------------------------------------------------------------------

def _fmt_price(val) -> str:
    if val is None:
        return "N/A"
    try:
        return f"${float(val):.2f}"
    except (TypeError, ValueError):
        return str(val)


def _build_research_markdown(r: dict, audit: dict) -> str:
    lines = []
    title = audit.get("title") or audit.get("slug") or "Deal"
    lines.append(f"# Competitive & Market Research: {title}")
    lines.append(f"\n**Merchant:** {audit.get('merchant_name') or 'N/A'}")
    lines.append(f"**Location:** {(audit.get('location') or {}).get('address') or 'N/A'}")
    lines.append(f"**Researched:** {r.get('researched_at', '')}")
    lines.append("")

    # ---- Key Findings ----
    dva = r.get("deal_value_assessment") or {}
    db = r.get("direct_booking") or {}
    rep = r.get("merchant_reputation") or {}
    gaps = r.get("content_gaps") or []
    competitors = r.get("competitors") or []

    groupon_price = _fmt_price(dva.get("groupon_price"))
    direct_price = _fmt_price(dva.get("direct_price") or db.get("price_per_person"))
    savings = _fmt_price(dva.get("actual_savings_dollars"))
    savings_pct = dva.get("actual_savings_pct")
    verdict = dva.get("verdict") or "N/A"
    yelp = rep.get("yelp_rating")
    google = rep.get("google_rating")
    groupon_rating = audit.get("groupon_rating")
    groupon_reviews = (audit.get("reviews") or {}).get("total", 0)
    high_gaps = len([g for g in gaps if g.get("impact") == "high"])

    lines.append("## Key Findings")
    lines.append(f"- **Groupon price:** {groupon_price} vs. {direct_price} direct booking — saves {savings} ({savings_pct or 'N/A'}%)")
    lines.append(f"- **Deal verdict:** {verdict}")
    if competitors:
        comp_prices = [c.get("price_per_person") for c in competitors if c.get("price_per_person")]
        if comp_prices:
            lines.append(f"- **Cheapest comparable competitor:** {_fmt_price(min(comp_prices))}")
    if yelp or google:
        rating_parts = []
        yelp_cnt = rep.get("yelp_review_count")
        if yelp:
            cnt_str = f"{int(yelp_cnt):,} reviews" if yelp_cnt else "?"
            rating_parts.append(f"Yelp {yelp}/5 ({cnt_str})")
        if google:
            rating_parts.append(f"Google {google}/5")
        if groupon_rating:
            rating_parts.append(f"Groupon {groupon_rating}/5 ({groupon_reviews:,} reviews)")
        lines.append(f"- **Merchant ratings:** {', '.join(rating_parts)}")
    if high_gaps:
        lines.append(f"- **High-impact content gaps:** {high_gaps} identified")
    lines.append("")

    # ---- Deal Value Assessment ----
    lines.append("## Deal Value Assessment")
    lines.append(f"- **Groupon Price:** {_fmt_price(dva.get('groupon_price'))}")
    lines.append(f"- **Direct Booking Price:** {_fmt_price(dva.get('direct_price'))}")
    lines.append(f"- **Actual Savings:** {_fmt_price(dva.get('actual_savings_dollars'))} ({dva.get('actual_savings_pct') or 'N/A'}% off)")
    lines.append(f"- **Groupon's Displayed Discount:** {dva.get('groupon_displayed_discount') or 'N/A'}")
    lines.append(f"- **Verdict:** {dva.get('verdict') or 'N/A'}")
    if dva.get("verdict_reasoning"):
        lines.append(f"\n> {dva['verdict_reasoning']}")
    if dva.get("best_competitor_price"):
        lines.append(f"\n- **Cheapest Competitor:** {_fmt_price(dva.get('best_competitor_price'))}")
    if dva.get("groupon_vs_competitor"):
        lines.append(f"- **vs. Competitor:** {dva['groupon_vs_competitor']}")
    lines.append("")

    # ---- Direct Booking ----
    lines.append("## Direct Booking")
    lines.append(f"- **Price:** {_fmt_price(db.get('price_per_person'))}")
    lines.append(f"- **Source:** {db.get('source_url') or 'N/A'}")
    if db.get("notes"):
        lines.append(f"- **Notes:** {db['notes']}")
    if db.get("booking_friction"):
        lines.append(f"- **Booking Friction:** {db['booking_friction']}")
    lines.append("")

    # ---- Competitors ----
    lines.append("## Competitor Pricing")
    if competitors:
        lines.append("| Business | City | Price/Person | Yelp | Google | Distance |")
        lines.append("|---|---|---|---|---|---|")
        for c in competitors:
            price = _fmt_price(c.get("price_per_person"))
            yelp_r = c.get("yelp_rating")
            yelp_n = c.get("yelp_review_count")
            google_r = c.get("google_rating")
            google_n = c.get("google_review_count")
            yelp_cell = f"{yelp_r}/5 ({yelp_n:,} reviews)" if yelp_r and yelp_n else (f"{yelp_r}/5" if yelp_r else "—")
            google_cell = f"{google_r}/5 ({google_n:,} reviews)" if google_r and google_n else (f"{google_r}/5" if google_r else "—")
            dist = c.get("distance_from_subject") or "N/A"
            lines.append(f"| {c.get('name') or '?'} | {c.get('city') or '?'} | {price} | {yelp_cell} | {google_cell} | {dist} |")
        lines.append("")
        for c in competitors:
            lines.append(f"### {c.get('name') or 'Competitor'}")
            lines.append(f"- **Price Notes:** {c.get('price_notes') or 'N/A'}")
            lines.append(f"- **Key Differentiator:** {c.get('key_differentiator') or 'N/A'}")
            if c.get("source_url"):
                lines.append(f"- **Source:** {c['source_url']}")
            lines.append("")
    else:
        lines.append("_No direct competitors identified_")
    lines.append("")

    # ---- Merchant Reputation ----
    lines.append("## Merchant Reputation")
    lines.append("| Platform | Rating | Reviews |")
    lines.append("|---|---|---|")
    def _fmt_count(v):
        try:
            return f"{int(v):,}"
        except (TypeError, ValueError):
            return "N/A"

    lines.append(f"| Yelp | {rep.get('yelp_rating') or 'N/A'} | {_fmt_count(rep.get('yelp_review_count'))} |")
    lines.append(f"| Google | {rep.get('google_rating') or 'N/A'} | {_fmt_count(rep.get('google_review_count'))} |")
    lines.append(f"| TripAdvisor | {rep.get('tripadvisor_rating') or 'N/A'} | {_fmt_count(rep.get('tripadvisor_review_count'))} |")
    lines.append(f"| Groupon | {audit.get('groupon_rating') or 'N/A'} | {_fmt_count((audit.get('reviews') or {}).get('total'))} |")
    lines.append("")

    pos_themes = rep.get("positive_themes") or []
    neg_themes = rep.get("negative_themes") or []
    if pos_themes:
        lines.append("### What Customers Love")
        for t in pos_themes:
            lines.append(f"- {t}")
        lines.append("")
    if neg_themes:
        lines.append("### Common Complaints")
        for t in neg_themes:
            lines.append(f"- {t}")
        lines.append("")

    for label, key in [("Positive Review Quotes", "review_quotes_positive"),
                       ("Negative Review Quotes", "review_quotes_negative")]:
        quotes = rep.get(key) or []
        if quotes:
            lines.append(f"### {label}")
            for q in quotes:
                lines.append(f"\n> \"{q.get('quote') or ''}\"")
            lines.append(f"> — *{q.get('source') or 'Unknown'}*")
            lines.append("")

    # ---- Category Context ----
    cat = r.get("category_context") or {}
    lines.append("## Category Context")
    lines.append(f"- **Category:** {cat.get('category') or 'N/A'}")
    lines.append(f"- **Typical Price Range:** {cat.get('typical_price_range') or 'N/A'}")
    lines.append(f"- **Typical Groupon Discount:** {cat.get('typical_groupon_discount') or 'N/A'}")
    lines.append(f"- **Market Position:** {cat.get('market_position') or 'N/A'}")
    if cat.get("notes"):
        lines.append(f"- **Notes:** {cat['notes']}")
    lines.append("")

    # ---- Content Gaps ----
    lines.append("## Content Gaps on Deal Page")
    if gaps:
        order = {"high": 0, "medium": 1, "low": 2}
        sorted_gaps = sorted(gaps, key=lambda g: order.get(g.get("impact", "low"), 3))
        for i, g in enumerate(sorted_gaps, 1):
            lines.append(f"\n**{i}. {g.get('gap') or ''}**")
            if g.get("evidence"):
                lines.append(f"\n{g['evidence']}")
    else:
        lines.append("_No content gaps identified_")
    lines.append("")

    # ---- Sources ----
    sources = r.get("sources") or []
    if sources:
        lines.append("## Sources")
        for s in sources:
            url = s.get("url") or ""
            title_s = s.get("title") or url
            lines.append(f"- [{title_s}]({url})" if url else f"- {title_s}")
        lines.append("")

    return "\n".join(lines)
