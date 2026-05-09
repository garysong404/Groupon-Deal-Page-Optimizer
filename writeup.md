# Project Write-Up

## What I Built

Built a category-aware pipeline that audits Groupon deal pages, researches competitors and customer sentiment, then generates prioritized conversion optimization proposals. All requirements — scraping, competitive research, optimization proposals, DuckDB queryable storage, image alt text extraction, and mobile vs desktop comparison — are fully implemented across all 20 deals.

### The Pipeline

**Stage 1 — Scrape (`scraper.py`):** Playwright renders each Groupon page in headless Chromium and extracts structured data from the embedded Apollo/GraphQL state (`__NEXT_DATA__`). This captures pricing options, actual discount percentages, highlight bullets, fine print, review distributions, location data, and badge signals.

**Stage 2 — Research (`researcher.py`):** Claude (with web search) acts as a market analyst: it finds the merchant's direct pricing, identifies competitors with prices and ratings, surfaces review themes, and flags content gaps between what the deal page says and what buyers actually need to know.

**Stage 3 — Optimize (`optimizer.py`):** Claude reads the audit and research together and produces a prioritized set of content recommendations — title rewrites, highlights rewrites, missing FAQs, SEO fixes, and image suggestions.

### Category-Aware Design

The pipeline branches by category — spas, car washes, dental, oil changes, boat tours, and more each have their own research and optimization logic. Because the key buying signals differ by category (a spa buyer cares about cancellation policy; a car wash buyer cares about whether it's full-service or automated), the code is structured so shared logic lives in common modules while category-specific prompts and evaluation criteria are applied per deal type.

### Scannable Output — Three Key-Findings Headers

Every output file is designed so an editor can assess the deal in seconds without reading the full document:

- **`audit_summary.md` — "Audit Findings Summary"** at the top lists exactly what standard content was and wasn't found on the page: number of pricing options, highlight bullets, FAQs, images, review count, schema types, and hours. Missing fields are flagged immediately, making it easy to spot thin or incomplete deal pages at a glance.

- **`research_report.md` — "Key Findings"** at the top shows: Groupon price vs. direct price, deal verdict (good / fair / risky), the cheapest comparable competitor price, merchant ratings across platforms, and the count of high-impact content gaps. An editor can decide whether a deal is worth optimizing before reading a single paragraph.

- **`optimization_proposal.md` — Deal summary callout** at the top diagnoses the deal in one line based on rating and sales volume — for example, *"Underperforming deal. Rating 3.3/5 and 750+ sold — comprehensive improvements recommended"* — so the severity of the issue is clear before any specific recommendations are read.

---

## What I Would Improve With More Time

**Proposal evaluation against real conversion data.**
Right now the optimization proposals are ranked based on editorial judgment and observed customer friction. With access to Groupon CTR, conversion rate, or purchase data, the ranking system could be calibrated against real performance outcomes — allowing the pipeline to learn which changes actually improve conversion versus which only appear important qualitatively.

**More structured experimentation.**
Many recommendations surfaced repeatedly across categories — such as missing FAQs, weak image sets, buried trust signals, and unclear pricing disclosures. With more time, I would build a lightweight experimentation framework to compare which recommendation types consistently correlate with stronger deal performance across categories.

**Higher reliability and monitoring for scraping.**
Playwright occasionally struggles with heavily hydrated pages or stale embedded state. Adding retry logic, scrape-health validation, and automatic reprocessing for incomplete audits would make the pipeline more production-reliable at scale.

---

## What Surprised Me During the Research

**Deal quality splits cleanly by rating.** Underperforming deals like New Looks Salon (2.4★) and Woodside Car Care (3.3★) require comprehensive structural changes — more images, richer highlight copy, additional FAQs, trust signals, and full service descriptions. High-rated deals like King Spa & Sauna Chicago (4.8★) and Flagship Cruises San Diego Harbor (4.8★) need only minor adjustments: a more specific FAQ, a clearer tier comparison, or a surfaced promo code. The optimization effort scales directly with the rating gap.

**The best-rated deals had the worst content.** Dragonfly Automotive (4.8★, 88% five-star reviews) had one stock image and eight highlight bullets — five of which were disclaimers. Three Oaks Car Wash (4.7★, 93% five-star reviews) had no mention of its 5-day rain-back guarantee anywhere on the deal page, even though that guarantee appeared in a customer review as the #1 reason to buy. High-rated merchants seem to let their rating do the selling; the content is an afterthought.

**A false discount claim was hiding in plain sight.** Auto Paradise's title reads "up to 56% off." Every single pricing option in the audit shows exactly −28% off. The "56% off" figure corresponds to no tier, no promo, and no combination — it simply doesn't exist in the data. This would fail a basic FTC accuracy review and likely erodes buyer trust when they calculate the real savings at checkout.

**The most buyer-friendly term was the least visible.** Auto Paradise allows repurchase every 30 days — effectively a subscription-priced car wash at a discount. Most comparable deals restrict repurchase to 180–365 days. This was in fine print only. The single detail most likely to drive repeat purchases was the one least likely to be seen.

**Low sales volume deserves more attention than low ratings.** Across 20 deals, it was difficult to find listings with genuinely poor ratings. The more telling signal turned out to be sales volume: there are shops sitting at a perfect 5.0★ with fewer than 20 total purchases. Low transaction volume appears to weaken the reliability of ratings as a standalone quality signal — making it a more honest red flag than the rating number itself.
