"""
Groupon deal page scraper.

Uses Playwright to fully render the Next.js/Apollo page, then extracts
structured data from __APOLLO_STATE__ (the normalized GraphQL cache embedded
in __NEXT_DATA__) and falls back to DOM parsing for anything missing.
"""

import json
import re
import time
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout


# ---------------------------------------------------------------------------
# Browser
# ---------------------------------------------------------------------------

def _fetch_html(url: str, timeout_ms: int = 30_000) -> tuple[str, str]:
    """Return (html, final_url) using headless Chromium at desktop viewport."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="en-US",
            viewport={"width": 1280, "height": 900},
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
        )
        page = ctx.new_page()
        # Block media to speed up load; we still get src attributes from HTML
        page.route(
            "**/*.{png,jpg,jpeg,gif,webp,svg,woff,woff2,ttf,mp4,mp3}",
            lambda r: r.abort(),
        )
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            page.wait_for_timeout(3000)
            try:
                page.wait_for_selector("h1, [data-testid], script#__NEXT_DATA__", timeout=8000)
            except PlaywrightTimeout:
                pass
        except PlaywrightTimeout as e:
            raise RuntimeError(f"Page load timed out: {e}") from e

        html = page.content()
        final_url = page.url
        browser.close()

    return html, final_url


def _fetch_html_mobile(url: str, timeout_ms: int = 30_000) -> str:
    """Return HTML rendered at iPhone-sized mobile viewport for comparison."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) "
                "Version/16.0 Mobile/15E148 Safari/604.1"
            ),
            locale="en-US",
            viewport={"width": 390, "height": 844},
            is_mobile=True,
            has_touch=True,
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
        )
        page = ctx.new_page()
        page.route(
            "**/*.{png,jpg,jpeg,gif,webp,svg,woff,woff2,ttf,mp4,mp3}",
            lambda r: r.abort(),
        )
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            page.wait_for_timeout(2000)
        except PlaywrightTimeout:
            pass
        html = page.content()
        browser.close()
    return html


def _compare_mobile_desktop(desktop_html: str, mobile_html: str) -> dict:
    """
    Compare key structural signals between desktop and mobile renders.
    Returns a summary of differences detectable from static HTML.
    """
    d_soup = BeautifulSoup(desktop_html, "lxml")
    m_soup = BeautifulSoup(mobile_html, "lxml")

    def _h1(soup):
        tag = soup.find("h1")
        return _clean(tag.get_text()) if tag else ""

    def _meta_desc(soup):
        tag = soup.find("meta", attrs={"name": "description"})
        return _clean(tag.get("content", "")) if tag else ""

    def _img_count(soup):
        return len(soup.find_all("img"))

    def _script_count(soup):
        return len(soup.find_all("script", src=True))

    def _has_sticky_cta(soup):
        text = soup.get_text().lower()
        return any(k in text for k in ["buy now", "get this deal", "add to cart"])

    d_h1 = _h1(d_soup)
    m_h1 = _h1(m_soup)

    return {
        "desktop_viewport": "1280x900",
        "mobile_viewport": "390x844 (iPhone 14)",
        "h1_match": d_h1 == m_h1,
        "desktop_h1": d_h1,
        "mobile_h1": m_h1,
        "meta_description_match": _meta_desc(d_soup) == _meta_desc(m_soup),
        "desktop_img_count": _img_count(d_soup),
        "mobile_img_count": _img_count(m_soup),
        "desktop_script_count": _script_count(d_soup),
        "mobile_script_count": _script_count(m_soup),
        "mobile_has_sticky_cta": _has_sticky_cta(m_soup),
        "desktop_has_sticky_cta": _has_sticky_cta(d_soup),
        "notes": (
            "H1 differs between mobile and desktop — possible content-serving difference."
            if d_h1 != m_h1 else
            "No structural differences detected between mobile and desktop renders."
        ),
    }


# ---------------------------------------------------------------------------
# Apollo GraphQL cache resolver
# ---------------------------------------------------------------------------

class ApolloResolver:
    """Resolves __ref pointers in Groupon's Apollo normalized cache."""

    def __init__(self, state: dict):
        self._state = state

    def get(self, key: str) -> dict:
        return self._state.get(key, {})

    def resolve(self, obj: Any, depth: int = 0) -> Any:
        """Recursively resolve __ref pointers up to depth 3."""
        if depth > 3:
            return obj
        if isinstance(obj, dict):
            if "__ref" in obj:
                return self.resolve(self.get(obj["__ref"]), depth + 1)
            return {k: self.resolve(v, depth) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.resolve(item, depth) for item in obj]
        return obj

    def by_type(self, typename: str) -> list[dict]:
        return [v for v in self._state.values() if isinstance(v, dict) and v.get("__typename") == typename]


# ---------------------------------------------------------------------------
# Price helpers
# ---------------------------------------------------------------------------

def _parse_price_obj(price_obj: dict | None) -> float | None:
    if not isinstance(price_obj, dict):
        return None
    amount = price_obj.get("amount")
    exponent = price_obj.get("currencyExponent", 2)
    if amount is None:
        return None
    try:
        return round(float(amount) / (10 ** exponent), 2)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# HTML content parsers
# ---------------------------------------------------------------------------

def _html_to_text_list(html: str | None) -> list[str]:
    """Convert an HTML string to a list of clean text bullet points."""
    if not html:
        return []
    soup = BeautifulSoup(html, "lxml")
    # Try list items first
    items = soup.find_all("li")
    if items:
        return [_clean(li.get_text(" ", strip=True)) for li in items if _clean(li.get_text())]
    # Fall back to paragraphs / divs
    blocks = soup.find_all(["p", "div"])
    results = []
    for b in blocks:
        text = _clean(b.get_text(" ", strip=True))
        if text and len(text) > 10 and text not in results:
            results.append(text)
    return results[:20]


def _html_strip(html: str | None) -> str:
    if not html:
        return ""
    return _clean(BeautifulSoup(html, "lxml").get_text(" ", strip=True))


def _clean(text: str | None) -> str:
    if not text:
        return ""
    return " ".join(str(text).strip().split())


def _parse_html_faqs(about_html: str) -> list[dict]:
    """Extract FAQ <details>/<summary> blocks from aboutDealHtml."""
    if not about_html:
        return []
    soup = BeautifulSoup(about_html, "lxml")

    def _detail_answer(detail_tag) -> str:
        """Get all text inside <details> excluding the <summary> question."""
        summary = detail_tag.find("summary")
        if summary:
            summary.extract()
        # Get remaining text — covers plain text nodes, <p>, <ul>, etc.
        return _clean(detail_tag.get_text(" ", strip=True))

    faqs = []
    # Look for <h2>FAQs</h2> section first for scoped extraction
    faq_header = soup.find(lambda t: t.name in ("h2", "h3") and "FAQ" in t.get_text().upper())
    if faq_header:
        for sibling in faq_header.find_next_siblings():
            if sibling.name == "details":
                q_tag = sibling.find("summary")
                if q_tag:
                    faqs.append({
                        "question": _clean(q_tag.get_text()),
                        "answer": _detail_answer(sibling),
                    })

    # Fall back: grab every <details> block on the page
    if not faqs:
        for detail in soup.find_all("details")[:10]:
            q_tag = detail.find("summary")
            if q_tag:
                faqs.append({
                    "question": _clean(q_tag.get_text()),
                    "answer": _detail_answer(detail),
                })
    return faqs


def _parse_about_highlights(about_html: str) -> list[str]:
    """Extract feature bullets from the styled aboutDealHtml."""
    if not about_html:
        return []
    soup = BeautifulSoup(about_html, "lxml")
    highlights = []
    for li in soup.find_all("li"):
        text = _clean(li.get_text(" ", strip=True))
        if text and len(text) > 5:
            highlights.append(text)
    # Also grab bold phrases as key highlights
    bolds = [_clean(b.get_text()) for b in soup.find_all("b") if len(_clean(b.get_text())) > 5]
    return (highlights or bolds)[:20]


# ---------------------------------------------------------------------------
# Deal extraction from Apollo state
# ---------------------------------------------------------------------------

def _extract_deal_from_apollo(apollo: dict, deal_id: str) -> dict:
    res = ApolloResolver(apollo)
    deal_key = f"Deal:{deal_id}"
    deal = res.get(deal_key)

    if not deal:
        # Try to find any Deal object
        deals = res.by_type("Deal")
        deal = deals[0] if deals else {}

    # ---- Basic info ----
    title = deal.get("title", "")
    subtitle = deal.get("subtitle", "")
    seo_title = deal.get("seoTitle", "")
    deal_url = deal.get("dealUrl", "")

    # ---- Merchant ----
    merchant_raw = res.resolve(deal.get("merchant") or {})
    merchant_name = merchant_raw.get("name", "")
    merchant_website = merchant_raw.get("websiteUrl", "")
    merchant_recs = merchant_raw.get("recommendations") or []
    merchant_rating = None
    merchant_review_total = None
    if merchant_recs and isinstance(merchant_recs, list) and isinstance(merchant_recs[0], dict):
        merchant_rating = merchant_recs[0].get("rating")
        merchant_review_total = merchant_recs[0].get("total")

    # ---- Category ----
    categorizations = deal.get("categorizations") or []
    category_path = []
    def _walk_cats(node):
        if isinstance(node, dict):
            cat_id = node.get("id", "")
            if cat_id:
                category_path.append(cat_id.replace("-", " ").title())
            for child in (node.get("children") or []):
                _walk_cats(child)
    for cat in categorizations:
        _walk_cats(cat)

    breadcrumbs = [res.resolve(b) for b in (deal.get("breadcrumbs") or [])]
    breadcrumb_names = [b.get("name", b.get("id", "")) for b in breadcrumbs if isinstance(b, dict)]

    # ---- Badges ----
    badges = [res.resolve(b) for b in (deal.get("badges") or [])]
    badge_names = [b.get("text", "") for b in badges if isinstance(b, dict)]

    # ---- Flags ----
    flags = deal.get("flags") or {}

    # ---- Pricing options ----
    options_refs = deal.get("options") or []
    pricing_options = []
    for opt_ref in options_refs:
        opt = res.resolve(opt_ref)
        if not isinstance(opt, dict):
            continue

        deal_price = _parse_price_obj(opt.get("unformattedPrice"))
        orig_price = _parse_price_obj(opt.get("unformattedStrikeThroughPrice"))
        # Use Groupon's displayed discount label; also compute actual savings
        discount_label = opt.get("discount", "")  # e.g. "-22%"
        discount_pct = None
        savings = None
        try:
            discount_pct = abs(float(discount_label.replace("%", "").replace("-", "").strip()))
        except (ValueError, AttributeError):
            if deal_price and orig_price and orig_price > 0:
                discount_pct = round((1 - deal_price / orig_price) * 100, 1)
        if deal_price and orig_price:
            savings = round(orig_price - deal_price, 2)

        # Limited sale (e.g. "Extra $6.50 Off Ends 5/8")
        limited_sale = opt.get("limitedSale") or {}
        limited_sale_price = _parse_price_obj(
            (limited_sale.get("limitedSaleOffer") or {}).get("unformattedOfferPrice")
        )
        limited_sale_label = (limited_sale.get("limitedSaleOffer") or {}).get("offerLabel", "")
        limited_sale_ends = limited_sale.get("endsAt", "")

        # Promo code
        promo = opt.get("promotion") or {}
        promo_code = promo.get("promocode", "")
        promo_price = _parse_price_obj(promo.get("price"))
        promo_message = promo.get("message", "")

        # Address
        loc_list = opt.get("redemptionLocations") or []
        loc = loc_list[0] if loc_list else {}
        address = f"{loc.get('streetAddress1', '')}, {loc.get('city', '')}, {loc.get('state', '')} {loc.get('country', '')}".strip(", ")

        pricing_options.append({
            "id": opt.get("id", ""),
            "title": opt.get("title", ""),
            "deal_price": deal_price,
            "original_price": orig_price,
            "discount_pct": discount_pct,
            "discount_label": discount_label,
            "savings": savings,
            "currency": "USD",
            "is_sold_out": opt.get("isSoldOut", False),
            "sold_quantity_message": opt.get("soldQuantityMessage", ""),
            "expires_at": opt.get("expiresAt", ""),
            "limited_sale": {
                "label": limited_sale_label,
                "price": limited_sale_price,
                "ends_at": limited_sale_ends,
            } if limited_sale_label else None,
            "promo_code": promo_code,
            "promo_price": promo_price,
            "promo_message": promo_message,
            "address": address,
            "buy_url": opt.get("buyUrl", ""),
        })

    # ---- Review summary ----
    review_summary = deal.get("reviewSummary") or {}
    review_distribution = {}
    dist = review_summary.get("distribution") or {}
    for star in ("_5", "_4", "_3", "_2", "_1"):
        d = dist.get(star) or {}
        review_distribution[star] = {
            "count": d.get("count", 0),
            "percentage": d.get("percentage", 0),
        }

    # ---- Sample reviews ----
    cr_container = deal.get("customerReviews") or {}
    cr_items = cr_container.get("items") or []
    sample_reviews = []
    for ref in cr_items:
        rev = res.resolve(ref)
        if not isinstance(rev, dict):
            continue
        user = res.resolve(rev.get("user") or {})
        sample_reviews.append({
            "id": rev.get("id", ""),
            "rating": rev.get("rating"),
            "text": _clean(rev.get("text", "")),
            "created_at": rev.get("createdAt", ""),
            "author": user.get("name", "") or user.get("displayName", "") or "Anonymous",
            "has_media": bool(rev.get("media")),
        })

    # ---- Highlights ----
    about_html = deal.get("aboutDealHtml", "") or ""
    highlights_html = deal.get("highlightsHtml", "") or ""
    highlights = _parse_about_highlights(about_html)
    if not highlights:
        highlights = _html_to_text_list(highlights_html)

    # ---- Fine print ----
    # Groupon stores fine print under a dynamic key with query params
    fine_print_html = ""
    for k, v in deal.items():
        if "finePrint" in k and isinstance(v, str):
            fine_print_html = v
            break
    fine_print = _html_to_text_list(fine_print_html)
    fine_print_raw = _html_strip(fine_print_html)

    # ---- FAQs ----
    # First try dedicated faqs field, then parse from aboutDealHtml
    faqs_raw = deal.get("faqs") or []
    if not faqs_raw:
        faqs_raw = _parse_html_faqs(about_html)

    # ---- Images ----
    deal_images = []
    for img in (deal.get("images") or []):
        if isinstance(img, dict):
            deal_images.append({
                "url": img.get("url", ""),
                "large_url": img.get("largeUrl", ""),
                "thumb_url": img.get("thumbUrl", ""),
                "alt_text": img.get("altText") or img.get("alt") or None,
            })
    videos = deal.get("videos") or []

    # ---- Location ----
    location_objs = res.by_type("RedemptionLocation")
    location = {}
    if location_objs:
        loc = location_objs[0]
        location = {
            "name": loc.get("name", ""),
            "address": loc.get("address", ""),
            "street": loc.get("streetAddress1", ""),
            "city": loc.get("name", ""),
            "state": loc.get("state", ""),
            "country": loc.get("country", ""),
            "lat": loc.get("lat"),
            "lng": loc.get("lng"),
            "phone": loc.get("phoneNumber", ""),
            "website": loc.get("websiteUrl", ""),
            "google_place_id": loc.get("googlePlaceId", ""),
            "directions_url": loc.get("directionsUrl", ""),
            "distance": loc.get("distance", ""),
            "open_hours": loc.get("openHours") or [],
            "amenities": [
                {"name": a.get("name", ""), "available": a.get("available")}
                for a in (loc.get("amenities") or [])
                if isinstance(a, dict)
            ],
        }

    # ---- Urgency ----
    urgency = deal.get("urgencyMessage") or {}
    urgency_text = urgency.get("messageText", "")
    urgency_count = urgency.get("count")
    urgency_type = urgency.get("type", "")

    # ---- Groupon rating + sold ----
    groupon_rating = deal.get("grouponRating")
    sold_quantity_message = deal.get("soldQuantityMessage", "")

    # ---- Amenities ----
    amenities = [
        {"name": a.get("name", ""), "available": a.get("available")}
        for a in (deal.get("amenities") or [])
        if isinstance(a, dict)
    ]

    # ---- Ends in ----
    ends_in = (deal.get("endsIn") or {}).get("endsAtIso", "")

    return {
        "title": title,
        "subtitle": subtitle,
        "seo_title": seo_title,
        "deal_url": deal_url,
        "merchant_name": merchant_name,
        "merchant_website": merchant_website,
        "merchant_rating": merchant_rating,
        "merchant_review_total": merchant_review_total,
        "category_path": category_path,
        "breadcrumbs": breadcrumb_names,
        "badges": badge_names,
        "flags": flags,
        "groupon_rating": groupon_rating,
        "sold_quantity_message": sold_quantity_message,
        "pricing_options": pricing_options,
        "highlights": highlights,
        "about_html": about_html,
        "highlights_html": highlights_html,
        "fine_print": fine_print,
        "fine_print_raw": fine_print_raw,
        "faqs": faqs_raw,
        "reviews": {
            "total": review_summary.get("total", 0),
            "rating": review_summary.get("rating"),
            "distribution": review_distribution,
            "samples": sample_reviews,
        },
        "deal_images": deal_images,
        "videos": videos,
        "location": location,
        "urgency": {
            "text": urgency_text,
            "count": urgency_count,
            "type": urgency_type,
        },
        "amenities": amenities,
        "ends_at": ends_in,
        "show_groupon_guarantee": deal.get("showGrouponGuarantee", False),
        "is_top_rated": flags.get("isTopRatedDeal", False),
        "is_giftable": flags.get("isGiftable", False),
    }


# ---------------------------------------------------------------------------
# SEO extraction
# ---------------------------------------------------------------------------

def _extract_image_alt_texts(soup: BeautifulSoup) -> list[dict]:
    """Extract src + alt text from all <img> tags in the rendered DOM."""
    results = []
    seen = set()
    for img in soup.find_all("img"):
        src = img.get("src") or img.get("data-src") or ""
        alt = img.get("alt", "")
        if src and src not in seen:
            seen.add(src)
            results.append({
                "src": src,
                "alt": alt if alt else None,
                "has_alt": bool(alt),
            })
    return results[:30]  # cap to avoid UI chrome noise


def _extract_seo(soup: BeautifulSoup) -> dict:
    def _meta(name: str, attr: str = "name") -> str:
        tag = soup.find("meta", attrs={attr: name})
        return _clean(tag.get("content", "")) if tag else ""

    title_tag = soup.find("title")
    canonical = soup.find("link", rel="canonical")

    return {
        "page_title": _clean(title_tag.string) if title_tag else "",
        "meta_description": _meta("description"),
        "meta_keywords": _meta("keywords"),
        "og_title": _meta("og:title", "property"),
        "og_description": _meta("og:description", "property"),
        "og_image": _meta("og:image", "property"),
        "canonical": canonical.get("href", "") if canonical else "",
        "h1": [_clean(h.get_text()) for h in soup.find_all("h1")],
        "h2": [_clean(h.get_text()) for h in soup.find_all("h2")],
        "h3": [_clean(h.get_text()) for h in soup.find_all("h3")],
    }


def _extract_json_ld(soup: BeautifulSoup) -> list[dict]:
    results = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
            results.extend(data if isinstance(data, list) else [data])
        except (json.JSONDecodeError, TypeError):
            pass
    return results


def _extract_page_tech(soup: BeautifulSoup, html: str, has_next_data: bool, json_ld_list: list) -> dict:
    return {
        "html_size_bytes": len(html.encode("utf-8")),
        "script_count": len(soup.find_all("script", src=True)),
        "stylesheet_count": len(soup.find_all("link", rel="stylesheet")),
        "image_tag_count": len(soup.find_all("img")),
        "has_next_data": has_next_data,
        "has_json_ld": bool(json_ld_list),
        "json_ld_types": [b.get("@type") for b in json_ld_list],
    }


def _extract_schema(json_ld_list: list[dict]) -> dict:
    schema = {}
    for block in json_ld_list:
        t = block.get("@type", "")
        if t in ("Product", "LocalBusiness", "Service"):
            schema["type"] = t
            schema["name"] = block.get("name", "")
            schema["description"] = block.get("description", "")
            schema["price"] = (block.get("offers") or {}).get("price", "")
            agg = block.get("aggregateRating") or {}
            schema["rating"] = agg.get("ratingValue", "")
            schema["review_count"] = agg.get("reviewCount", "")
        elif t == "BreadcrumbList":
            schema["breadcrumbs"] = [
                item.get("name") or (item.get("item") or {}).get("name") or ""
                for item in (block.get("itemListElement") or [])
            ]
    return schema


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def scrape_deal(url: str) -> dict:
    """Scrape a Groupon deal URL and return a full structured audit dict."""
    from urllib.parse import urlparse
    slug = urlparse(url).path.strip("/").split("/")[-1]

    # --- Desktop render ---
    print(f"[scraper] Fetching (desktop): {url}")
    html, final_url = _fetch_html(url)
    print(f"[scraper] Got {len(html):,} chars of HTML")

    soup = BeautifulSoup(html, "lxml")

    # --- Mobile render for comparison ---
    print(f"[scraper] Fetching (mobile): {url}")
    try:
        mobile_html = _fetch_html_mobile(url)
        mobile_comparison = _compare_mobile_desktop(html, mobile_html)
    except Exception as exc:
        print(f"[scraper] Mobile render failed (non-fatal): {exc}")
        mobile_comparison = {"error": str(exc)}

    # --- Image alt texts from DOM ---
    image_alt_texts = _extract_image_alt_texts(soup)

    # --- Data sources ---
    next_tag = soup.find("script", id="__NEXT_DATA__")
    next_data = {}
    if next_tag and next_tag.string:
        try:
            next_data = json.loads(next_tag.string)
        except json.JSONDecodeError:
            pass

    page_props = (next_data.get("props") or {}).get("pageProps") or {}
    apollo = page_props.get("__APOLLO_STATE__") or {}
    deal_id = page_props.get("dealId") or slug

    json_ld_list = _extract_json_ld(soup)
    seo = _extract_seo(soup)
    page_tech = _extract_page_tech(soup, html, bool(next_data), json_ld_list)
    schema = _extract_schema(json_ld_list)

    print(f"[scraper] Apollo keys: {len(apollo)}, deal_id: {deal_id}")

    if apollo:
        deal_data = _extract_deal_from_apollo(apollo, deal_id)
    else:
        print("[scraper] WARNING: No Apollo state found, falling back to DOM-only extraction")
        deal_data = _fallback_dom_extract(soup)

    return {
        "url": url,
        "final_url": final_url,
        "slug": slug,
        "scraped_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        **deal_data,
        "image_alt_texts": image_alt_texts,
        "mobile_vs_desktop": mobile_comparison,
        "seo": seo,
        "schema_markup": schema,
        "page_tech": page_tech,
    }


def _fallback_dom_extract(soup: BeautifulSoup) -> dict:
    """Minimal DOM-based extraction when Apollo state is unavailable."""
    h1 = soup.find("h1")
    prices = re.findall(r"\$[\d,]+(?:\.\d{2})?", soup.get_text())
    return {
        "title": _clean(h1.get_text()) if h1 else "",
        "subtitle": "",
        "seo_title": "",
        "deal_url": "",
        "merchant_name": "",
        "merchant_website": "",
        "merchant_rating": None,
        "merchant_review_total": None,
        "category_path": [],
        "breadcrumbs": [],
        "badges": [],
        "flags": {},
        "groupon_rating": None,
        "sold_quantity_message": "",
        "pricing_options": [],
        "highlights": [],
        "about_html": "",
        "highlights_html": "",
        "fine_print": [],
        "fine_print_raw": "",
        "faqs": [],
        "reviews": {"total": 0, "rating": None, "distribution": {}, "samples": []},
        "deal_images": [],
        "videos": [],
        "location": {},
        "urgency": {"text": "", "count": None, "type": ""},
        "amenities": [],
        "ends_at": "",
        "show_groupon_guarantee": False,
        "is_top_rated": False,
        "is_giftable": False,
        "_dom_prices_detected": list(dict.fromkeys(prices))[:10],
    }


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------

def save_audit(audit: dict, output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)

    json_path = output_dir / "audit.json"
    with open(json_path, "w", encoding="utf-8") as f:
        # Exclude raw HTML blobs from JSON (stored in summary instead)
        clean = {k: v for k, v in audit.items() if k not in ("about_html", "highlights_html")}
        json.dump(clean, f, indent=2, ensure_ascii=False, default=str)

    md_path = output_dir / "audit_summary.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(_build_audit_markdown(audit))

    return json_path, md_path


def _fmt_price(val) -> str:
    if val is None:
        return "N/A"
    try:
        return f"${float(val):.2f}"
    except (TypeError, ValueError):
        return str(val)


def _build_audit_markdown(a: dict) -> str:  # noqa: C901
    lines = []
    title = a.get("title") or a.get("slug") or "Deal"

    lines.append(f"# Deal Page Audit: {title}")
    lines.append(f"\n**URL:** {a.get('url', '')}  |  **Scraped:** {a.get('scraped_at', '')}")
    lines.append("")

    # ---- Common references used throughout ----
    reviews = a.get("reviews") or {}
    highlights = a.get("highlights") or []
    pricing = a.get("pricing_options") or []
    urgency = a.get("urgency") or {}
    badges = a.get("badges") or []
    seo = a.get("seo") or {}
    schema = a.get("schema_markup") or {}
    page_tech = a.get("page_tech") or {}
    faqs = a.get("faqs") or []
    opt0 = pricing[0] if pricing else {}

    # Pricing inconsistency: FAQ price vs. original price
    import re as _re
    faq_price_mismatch = False
    faq_price_text = ""
    original_price = opt0.get("original_price")
    for faq in faqs:
        ans = (faq.get("answer") or "").lower()
        if "admission" in ans or "per person" in ans or "price" in (faq.get("question") or "").lower():
            m = _re.search(r"\$(\d+)", ans)
            if m and original_price and abs(float(m.group(1)) - original_price) > 1:
                faq_price_mismatch = True
                faq_price_text = f"FAQ states ${m.group(1)}/person; deal's listed original price is ${original_price:.0f}/person"
            break

    # Build extraction status
    rev_total = reviews.get("total", 0)
    loc = a.get("location") or {}
    imgs = a.get("deal_images") or []
    videos = a.get("videos") or []
    jld_types = page_tech.get("json_ld_types") or []
    h2s = seo.get("h2") or []
    meta_desc = seo.get("meta_description") or ""
    captured = []
    missed = []

    # Deal identity
    if a.get("title") and a.get("merchant_name"):
        captured.append("deal title, merchant, category, and URL")
    else:
        missed.append("deal title or merchant name")

    # Pricing
    if pricing:
        promo_notes = []
        if opt0.get("limited_sale"):
            promo_notes.append("limited sale")
        if opt0.get("promo_code"):
            promo_notes.append("promo code")
        price_str = f"{len(pricing)} pricing option(s)"
        if promo_notes:
            price_str += f" with {' and '.join(promo_notes)}"
        captured.append(price_str)
    else:
        missed.append("pricing options")

    # Location & hours
    if loc.get("address"):
        hours_note = f", {len(loc.get('open_hours') or [])} days of hours" if loc.get("open_hours") else ""
        captured.append(f"location and address{hours_note}")
    else:
        missed.append("location / address")

    # Highlights
    if highlights:
        captured.append(f"{len(highlights)} highlight bullets")
    else:
        missed.append("highlights")

    # Fine print
    fp = a.get("fine_print") or []
    if fp:
        captured.append(f"{len(fp)} fine print items")
    else:
        missed.append("fine print")

    # FAQs
    if faqs:
        captured.append(f"{len(faqs)} FAQs")
    else:
        missed.append("FAQs")

    # Reviews
    if rev_total:
        dist_note = " with rating distribution" if reviews.get("distribution") else ""
        sample_note = f" and {len(reviews.get('samples') or [])} sample reviews" if reviews.get("samples") else ""
        captured.append(f"{rev_total:,} reviews{dist_note}{sample_note}")
    else:
        missed.append("review data")

    # Images & media
    if imgs:
        media_note = f", {len(videos)} video(s)" if videos else ""
        captured.append(f"{len(imgs)} deal images{media_note}")
    else:
        missed.append("deal images")

    # SEO
    seo_parts = []
    if seo.get("page_title"):
        seo_parts.append("meta title")
    if meta_desc:
        seo_parts.append("meta description")
    if seo.get("h1"):
        seo_parts.append(f"{len(seo.get('h1') or [])} H1")
    if h2s:
        seo_parts.append(f"{len(h2s)} H2 tags")
    if seo_parts:
        captured.append(f"SEO metadata ({', '.join(seo_parts)})")
    else:
        missed.append("SEO metadata")

    # Schema
    if jld_types:
        captured.append(f"schema markup ({', '.join(str(t) for t in jld_types)})")
    else:
        missed.append("schema / JSON-LD markup")

    lines.append("## Audit Findings Summary")
    lines.append("")
    lines.append("**Successfully extracted:**")
    for item in captured:
        lines.append(f"- {item}")
    lines.append("")
    if missed:
        lines.append("**Not captured / incomplete:**")
        for item in missed:
            lines.append(f"- {item}")
        lines.append("")
    else:
        lines.append("_All expected fields captured._")
        lines.append("")

    # ---- Section 1: Structured Deal Data ----
    lines.append("## 1. Structured Deal Data")
    lines.append("")

    lines.append("### Deal Identity")
    lines.append("| Field | Value |")
    lines.append("|---|---|")
    lines.append(f"| Title | {a.get('title') or '_Not found_'} |")
    lines.append(f"| SEO Title | {a.get('seo_title') or '_Not found_'} |")
    lines.append(f"| Merchant | {a.get('merchant_name') or '_Not found_'} |")
    lines.append(f"| Merchant Website | {a.get('merchant_website') or '_Not found_'} |")
    lines.append(f"| Category | {' > '.join(a.get('category_path') or []) or '_Not found_'} |")
    lines.append(f"| Groupon Rating | {a.get('groupon_rating') or '_Not found_'} / 5 |")
    lines.append(f"| Merchant Rating (Groupon) | {a.get('merchant_rating') or '_Not found_'} / 5 ({a.get('merchant_review_total') or '?'} total) |")
    lines.append(f"| Sold Count | {a.get('sold_quantity_message') or '_Not found_'} |")
    lines.append(f"| Badges | {', '.join(badges) or '_None_'} |")
    lines.append(f"| Top Rated | {a.get('is_top_rated')} |")
    lines.append(f"| Giftable | {a.get('is_giftable')} |")
    lines.append(f"| Deal Ends | {a.get('ends_at') or '_Not found_'} |")
    if urgency.get("text"):
        lines.append(f"| Urgency Signal | {urgency['text']} ({urgency.get('type', '')}) |")
    lines.append("")

    lines.append("### Pricing")
    if pricing:
        lines.append("| Option | Deal Price | Original Price | Discount | Savings | Sold |")
        lines.append("|---|---|---|---|---|---|")
        for opt in pricing:
            lines.append(
                f"| {opt.get('title') or 'Unnamed'} "
                f"| {_fmt_price(opt.get('deal_price'))} "
                f"| {_fmt_price(opt.get('original_price'))} "
                f"| {opt.get('discount_label') or 'N/A'} "
                f"| {_fmt_price(opt.get('savings'))} "
                f"| {opt.get('sold_quantity_message') or 'N/A'} |"
            )
        lines.append("")
        for opt in pricing:
            promos = []
            if opt.get("limited_sale"):
                ls = opt["limited_sale"]
                promos.append(f"Limited Sale: {ls.get('label')} → {_fmt_price(ls.get('price'))} (ends {ls.get('ends_at')})")
            if opt.get("promo_code"):
                promos.append(f"Promo Code: `{opt['promo_code']}` — {opt.get('promo_message')} → {_fmt_price(opt.get('promo_price'))}")
            if promos:
                lines.append(f"**Active promotions on \"{opt.get('title') or 'Option'}\":**")
                for promo in promos:
                    lines.append(f"- {promo}")
                lines.append("")
        if faq_price_mismatch:
            lines.append(f"> ⚠ **Pricing note:** {faq_price_text}. These figures do not match and should be reconciled against the merchant's official pricing page.")
            lines.append("")
    else:
        lines.append("_No structured pricing data found_")
        lines.append("")

    loc = a.get("location") or {}
    if loc:
        lines.append("### Location")
        lines.append(f"- **Address:** {loc.get('address') or loc.get('street') or 'N/A'}")
        lines.append(f"- **Phone:** {loc.get('phone') or 'N/A'}")
        lines.append(f"- **Website:** {loc.get('website') or 'N/A'}")
        avail = [x["name"] for x in (loc.get("amenities") or []) if x.get("available")]
        unavail = [x["name"] for x in (loc.get("amenities") or []) if not x.get("available")]
        if avail:
            lines.append(f"- **Amenities (available):** {', '.join(avail)}")
        if unavail:
            lines.append(f"- **Amenities (not available):** {', '.join(unavail)}")
        hours = loc.get("open_hours") or []
        if hours:
            day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
            hour_parts = []
            for h in hours:
                if isinstance(h, dict):
                    dow = h.get("dayOfWeek", 0)
                    d = day_names[(dow - 1) % 7] if 1 <= dow <= 7 else str(dow)
                    now = " *(now)*" if h.get("openNow") else ""
                    hour_parts.append(f"{d} {h.get('displayTime', 'N/A')}{now}")
            lines.append(f"- **Hours:** {' | '.join(hour_parts)}")
        lines.append("")

    # ---- Section 2: Page Content (As Extracted) ----
    lines.append("## 2. Page Content (As Extracted)")
    lines.append("")

    lines.append("### Highlights on Page")
    if highlights:
        for h in highlights:
            lines.append(f"- {h}")
    else:
        lines.append("_Not found_")
    lines.append("")

    fp = a.get("fine_print") or []
    lines.append("### Fine Print / Terms")
    if fp:
        for item in fp:
            lines.append(f"- {item}")
    elif a.get("fine_print_raw"):
        lines.append(a["fine_print_raw"][:1000])
    else:
        lines.append("_Not found_")
    lines.append("")

    lines.append("### FAQs on Page")
    if faqs:
        for faq in faqs:
            if isinstance(faq, dict):
                lines.append(f"\n**Q: {faq.get('question') or ''}**")
                lines.append(f"A: {faq.get('answer') or ''}")
    else:
        lines.append("_No FAQs found_")
    lines.append("")

    # ---- Section 3: Reviews & Social Proof ----
    lines.append("## 3. Reviews & Social Proof")
    lines.append("")
    lines.append(f"- **Groupon:** {reviews.get('rating') or 'N/A'} / 5  ({reviews.get('total') or 0:,} reviews)")
    lines.append("")
    dist = reviews.get("distribution") or {}
    if dist:
        lines.append("| Stars | Count | % |")
        lines.append("|---|---|---|")
        for star in ("_5", "_4", "_3", "_2", "_1"):
            d = dist.get(star) or {}
            label = star.replace("_", "") + "★"
            lines.append(f"| {label} | {d.get('count', 0):,} | {d.get('percentage', 0)}% |")
        lines.append("")
    samples = reviews.get("samples") or []
    if samples:
        lines.append("**Sample Reviews (most recent):**")
        lines.append("")
        for s in samples:
            stars = "★" * int(s.get("rating") or 0)
            lines.append(f"> {stars} \"{s.get('text') or ''}\"  — {s.get('author') or 'Anonymous'} ({s.get('created_at', '')[:10]})")
            lines.append("")

    # ---- Section 4: Images & Media ----
    lines.append("## 4. Images & Media")
    imgs = a.get("deal_images") or []
    videos = a.get("videos") or []
    lines.append(f"- **Deal images (from Apollo state):** {len(imgs)}")
    lines.append(f"- **Total `<img>` tags on page:** {page_tech.get('image_tag_count') or 0} (includes UI icons)")
    lines.append(f"- **Videos:** {len(videos)} (YouTube Reel present: {'yes' if any(isinstance(v, dict) and v.get('youtubeId') for v in videos) else 'no'})")
    if imgs:
        lines.append("")
        lines.append("**Deal image URLs (first 5):**")
        for img in imgs[:5]:
            lines.append(f"- {img.get('large_url') or img.get('url') or ''}")
    lines.append("")

    # ---- Section 5: Observed UX / Content Issues ----
    lines.append("## 5. Observed UX / Content Issues")
    lines.append("_Factual observations about the existing page — not recommendations._")
    lines.append("")
    issue_num = 0

    about_raw = a.get("about_deal_raw") or ""
    hl_lower = " ".join(highlights).lower()
    for feat, kw in [("on-site restaurant", "restaurant"), ("movie theater", "movie theater")]:
        if kw in about_raw.lower() and kw not in hl_lower:
            issue_num += 1
            lines.append(f"{issue_num}. The following facilities are referenced in the deal's HTML description but do not appear in the extracted highlight bullets: **{feat}**.")
    op_bullets = [h for h in highlights if any(
        x in h.lower() for x in ["weekday", "weekend", "show your", "that's it", "just $1", "am -", "pm"]
    )]
    if op_bullets:
        issue_num += 1
        lines.append(f"{issue_num}. {len(op_bullets)} highlight bullet(s) contain operational/scheduling text (e.g. hours windows, redemption instructions) rather than experience selling points.")
    if faq_price_mismatch:
        issue_num += 1
        lines.append(f"{issue_num}. {faq_price_text.capitalize()}. The discrepancy creates an ambiguous savings claim.")
    if not issue_num:
        lines.append("_No UX/content issues detected._")
    lines.append("")

    # ---- Section 6: SEO Observations ----
    lines.append("## 6. SEO Observations")
    lines.append("")
    lines.append("| Element | Current Value | Notes |")
    lines.append("|---|---|---|")
    meta_title = seo.get("page_title") or "_Not set_"
    canonical = seo.get("canonical") or "_Not set_"
    h1s = seo.get("h1") or []
    lines.append(f"| Meta Title | {meta_title} | — |")
    lines.append(f"| Meta Description | {meta_desc or '_Not set_'} | {len(meta_desc)} chars |")
    lines.append(f"| Canonical URL | {canonical} | — |")
    lines.append(f"| H1 ({len(h1s)}) | {'; '.join(h1s[:2]) or '_None_'} | — |")
    lines.append(f"| H2 count | {len(h2s)} | {'High — may dilute topical authority' if len(h2s) > 15 else '—'} |")
    lines.append("")

    jld_types = page_tech.get("json_ld_types") or []
    lines.append("**Schema Markup Present:**")
    lines.append(f"- Types detected: {', '.join(str(t) for t in jld_types) or 'None'}")
    bc_path = schema.get("breadcrumbs") or []
    if bc_path:
        lines.append(f"- Breadcrumb path: {' > '.join(bc_path)}")
    has_aggregate_rating = bool(schema.get("rating"))
    if not has_aggregate_rating and rev_total > 100:
        lines.append("- AggregateRating schema: **not present** (review data exists but not exposed in structured data)")
    lines.append("")

    # ---- Section 7: Technical Details ----
    lines.append("## 7. Technical Details")
    lines.append(f"- HTML size: {page_tech.get('html_size_bytes', 0):,} bytes")
    lines.append(f"- External script tags: {page_tech.get('script_count') or 0}")
    lines.append(f"- Stylesheets: {page_tech.get('stylesheet_count') or 0}")
    lines.append(f"- __NEXT_DATA__ present: {page_tech.get('has_next_data')}")
    lines.append(f"- JSON-LD blocks: {len(jld_types)} ({', '.join(str(t) for t in jld_types) or 'none'})")
    lines.append("")

    return "\n".join(lines)
