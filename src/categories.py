"""
Category configuration for the Groupon deal optimization pipeline.

Each category defines:
  - groupon_path_keywords: strings to match against the scraped category_path
  - buyer_signals: what drives conversion decisions for this category
  - friction_points: what drives negative reviews
  - research_task: additional searches appended to the research prompt
  - optimizer_context: category-specific priorities injected into the optimizer prompt
"""

from __future__ import annotations

CATEGORIES: dict[str, dict] = {
    "spa": {
        "name": "Day Spa / Sauna / Massage",
        "groupon_path_keywords": [
            "spa", "sauna", "day spa", "massage", "hot tub", "bathhouse",
            "jjimjilbang", "korean spa",
        ],
        "buyer_signals": [
            "Cleanliness and facility upkeep",
            "Exact inclusions vs. add-on upsells (massage, food, specific rooms)",
            "Nudity, age, and dress-code policies",
            "Weekend capacity and wait times",
            "First-timer confidence (what to expect, what to bring)",
            "Value vs. walking in directly",
        ],
        "friction_points": [
            "Undisclosed nudity or age requirements — surprise for first-timers",
            "Weekend capacity denial (first-come, first-served, no advance guarantee)",
            "Ambiguity about what's included vs. what costs extra",
            "Staff language barriers",
        ],
        "research_task": """\

6. SPA-SPECIFIC RESEARCH
   a. POLICIES — Search "[merchant name] nudity policy" and "[merchant name] age requirement".
      Does the spa have any undisclosed clothing, nudity, or age rules that differ from the
      Groupon fine print? Note them verbatim.
   b. CAPACITY — Search "[merchant name] wait time" and "[merchant name] crowded".
      Are there reports of being turned away or long waits on weekends/holidays?
      Is the facility first-come, first-served or reservation-based?
   c. INCLUSIONS — Search "[merchant name] what is included" and visit the merchant website.
      What exactly is covered by the Groupon admission vs. what costs extra (massage, food,
      specific rooms, robes, lockers)? Note any bundle deals that undercut the Groupon price.
""",
        "optimizer_context": """\

CATEGORY: Day Spa / Sauna / Massage
Highest-priority buyer concerns:
  1. First-timer expectations — undisclosed nudity/age/dress rules are the #1 source of
     preventable 1-star reviews. A single FAQ answer eliminates this category of complaint.
  2. Capacity timing — if reviews mention weekend overcrowding or denial of entry, one
     "pro tip" bullet in the highlights converts the complaint into planning advice.
  3. Inclusions clarity — buyers need to know what their admission covers vs. what costs
     extra. Ambiguity about add-ons (massage, food) is a common post-visit complaint.
Trust signals that convert: cleanliness mentions, therapist skill, total review volume.
""",
    },

    "nail_salon": {
        "name": "Nail Salon / Hair / Beauty",
        "groupon_path_keywords": [
            "nail", "manicure", "pedicure", "acrylic", "gel", "wax", "hair salon",
            "hair", "blowout", "beauty salon",
        ],
        "buyer_signals": [
            "Photos of actual work / portfolio",
            "Sanitation and hygiene practices",
            "Appointment required vs. walk-in",
            "Exact services included (gel? acrylic? polish change only?)",
            "Technician skill and experience",
            "Upsell risk at checkout",
        ],
        "friction_points": [
            "No photos of actual nail/hair work — buyers can't judge quality",
            "Walk-in confusion — buyers show up without an appointment and wait",
            "Sanitation concerns (reused files, tools not sterilized)",
            "Bait-and-switch at checkout (deal doesn't cover the service assumed)",
        ],
        "research_task": """\

6. NAIL/BEAUTY SALON–SPECIFIC RESEARCH
   a. APPOINTMENT POLICY — Search "[merchant name] walk-in" or "[merchant name] appointment".
      Is the service walk-in or appointment only? Are there waits? How far in advance to book?
   b. PORTFOLIO / WORK QUALITY — Search "[merchant name] nail photos" or "[merchant name] Instagram".
      Find photos of actual work to assess quality level. Note if portfolio exists online.
   c. SANITATION CONCERNS — Search "[merchant name] reviews sanitation" or "[merchant name] dirty".
      Any complaints about reused tools, unsanitary equipment, or hygiene issues?
   d. SERVICE SCOPE — Verify exactly what the Groupon covers (e.g. gel vs. regular polish,
      full set vs. fill, shampoo + cut vs. cut only). Note any commonly reported upsells.
""",
        "optimizer_context": """\

CATEGORY: Nail Salon / Hair / Beauty
Highest-priority buyer concerns:
  1. Portfolio / work photos — buyers cannot evaluate quality without seeing example work.
     If the page has no photos of actual nail/hair results, this is the #1 missing element.
  2. Appointment vs. walk-in — unclear booking creates day-of frustration. A single line
     in the highlights ("appointment required — book at [link]" or "walk-ins welcome")
     prevents the most common operational complaint.
  3. Exact service scope — what the deal covers must be explicit to prevent checkout upsells
     (e.g. "gel included" or "regular polish only, gel +$X extra").
Trust signals that convert: technician name/photo, years of experience, sterilization mention.
""",
    },

    "dental": {
        "name": "Dental / Teeth Whitening / Medical Aesthetics",
        "groupon_path_keywords": [
            "dental", "teeth whitening", "whitening", "orthodont", "dentist",
            "cavi-lipo", "lipo", "body contouring", "coolsculpt", "laser",
        ],
        "buyer_signals": [
            "Provider credentials and license",
            "Before/after results (photos)",
            "Pain level and comfort assurance",
            "Exact inclusions (X-rays? exam? cleaning? whitening sessions?)",
            "Safety and clinical environment",
            "Value vs. direct booking or dental office",
        ],
        "friction_points": [
            "No provider credentials visible — buyers hesitate on medical services",
            "No before/after photos — buyers can't assess results",
            "Ambiguity about number of sessions or treatment scope",
            "Pain or side effect concerns unaddressed",
            "Hidden fees at appointment (X-rays charged separately, etc.)",
        ],
        "research_task": """\

6. DENTAL/MEDICAL AESTHETICS–SPECIFIC RESEARCH
   a. PROVIDER CREDENTIALS — Search "[provider name] license [state]" or "[clinic name] accreditation".
      Is the provider licensed? Any disciplinary history? Note full credentials prominently.
   b. BEFORE/AFTER RESULTS — Search "[merchant name] before after" or "[merchant name] results photos".
      Find before/after photos. Are results visible? Are they consistent with the deal's claims?
   c. EXACT INCLUSIONS — Search "[merchant name] what is included" and "[deal type] what to expect".
      How many sessions? What's covered (exam, X-rays, cleaning, whitening, follow-up)?
      What costs extra? Are there common upsells reported at checkout?
   d. SAFETY / SIDE EFFECTS — Search "[merchant name] side effects" or "[treatment type] risks".
      Any reported adverse outcomes? Pain level? Post-treatment care requirements?
""",
        "optimizer_context": """\

CATEGORY: Dental / Teeth Whitening / Medical Aesthetics
Highest-priority buyer concerns:
  1. Provider credentials — for any medical or cosmetic procedure, the provider's license,
     certifications, and years of experience MUST be visible. Absence is the #1 trust barrier.
  2. Before/after photos — buyers need visual proof of results before committing to a medical
     aesthetic procedure. Missing photos are the single biggest conversion barrier.
  3. Exact inclusions — "what does this procedure include" is the most common pre-purchase
     question. Vague descriptions drive abandonment or post-visit disputes.
  4. Pain and safety — unaddressed concerns about discomfort or side effects drive drop-off.
     A short "what to expect" section dramatically improves confidence for new buyers.
Trust signals that convert: provider photo + credentials, before/after gallery, clinic photos.
""",
    },

    "boat_tour": {
        "name": "Boat Tour / Harbor Cruise / Whale Watching",
        "groupon_path_keywords": [
            "boat", "tour", "cruise", "whale", "harbor", "sailing", "fishing",
            "water tour", "bay", "excursion",
        ],
        "buyer_signals": [
            "Departure schedule (days, times, frequency)",
            "Weather / cancellation policy",
            "What's included (food, drinks, commentary, equipment)",
            "Capacity and crowd size",
            "Duration and what to expect",
            "What to bring / wear",
        ],
        "friction_points": [
            "No departure schedule visible — buyers can't plan",
            "Weather/cancellation policy missing — biggest anxiety for boat tours",
            "Inclusions ambiguity (is food included? alcohol? binoculars?)",
            "No capacity info — buyers worry about crowding",
            "Seasickness risk not addressed",
        ],
        "research_task": """\

6. BOAT TOUR–SPECIFIC RESEARCH
   a. SCHEDULE — Search "[merchant name] departure times" and visit the merchant website.
      What days/times do tours run? How frequently? How far in advance must you book?
      Is the Groupon valid on all departure times or restricted days?
   b. CANCELLATION POLICY — Search "[merchant name] cancellation" and "[merchant name] weather policy".
      What happens if weather is bad? Full refund? Reschedule? Buyer-initiated cancel terms?
   c. INCLUSIONS — Search "[merchant name] what is included".
      Is food or drink included? Commentary? Equipment (binoculars, fish bait, life jackets)?
      What do guests need to bring?
   d. CAPACITY — Search "[merchant name] reviews crowded" or "[merchant name] boat size".
      How many passengers? Any complaints about overcrowding or poor sightlines?
""",
        "optimizer_context": """\

CATEGORY: Boat Tour / Harbor Cruise / Whale Watching
Highest-priority buyer concerns:
  1. Departure schedule — if the page doesn't show days/times, buyers cannot commit to a
     purchase. A clear schedule or "check availability at [link]" is mandatory.
  2. Weather/cancellation policy — the #1 anxiety for outdoor/weather-dependent activities.
     One sentence answering "what if it rains or the tour is cancelled?" converts hesitant buyers.
  3. Inclusions — what's included vs. what to bring (food, sunscreen, layers) is the most
     common FAQ gap. A "What to bring" section prevents day-of disappointment.
  4. Duration and what to expect — first-time buyers need a "here's what happens on the tour"
     narrative to visualize the experience and reduce abandonment.
Trust signals that convert: captain/guide credentials, wildlife sighting rate, recent photos.
""",
    },

    "oil_change": {
        "name": "Oil Change / Auto Service",
        "groupon_path_keywords": [
            "oil change", "car care", "tire rotation", "lube", "valvoline",
            "jiffy lube", "auto service", "oil and filter", "auto repair",
        ],
        "buyer_signals": [
            "Exact service inclusions (filter? tire rotation? fluids?)",
            "Oil type and brand (conventional / synthetic blend / full synthetic)",
            "Wait time estimate",
            "No-upsell assurance",
            "Appointment vs. drive-in",
            "Vehicle compatibility (make/model restrictions?)",
        ],
        "friction_points": [
            "Upsell pressure at the shop — buyers feel ambushed with add-ons",
            "Unclear inclusions — filter included or not? Which fluids?",
            "Oil type mismatch — deal covers conventional but car needs synthetic",
            "Long wait with no appointment system",
            "Vehicle type restrictions not disclosed",
        ],
        "research_task": """\

6. OIL CHANGE–SPECIFIC RESEARCH
   a. EXACT INCLUSIONS — Search "[merchant name] oil change includes" and visit the merchant website.
      Does the deal include: oil filter replacement? Tire rotation? Fluid top-off? Multi-point
      inspection? Exactly what oil type / grade is included (conventional, blend, full synthetic)?
   b. UPSELL COMPLAINTS — Search "[merchant name] reviews upsell" or "[merchant name] reviews pressure".
      Are there complaints about being pressured to add services at the shop?
      Note verbatim quotes about checkout experience.
   c. WAIT TIME — Search "[merchant name] wait time" and "[merchant name] appointment".
      Is it drive-in or appointment required? Typical wait: 20 min? 1 hour?
   d. VEHICLE RESTRICTIONS — Note if the deal has max mileage, vehicle type, or oil capacity limits.
""",
        "optimizer_context": """\

CATEGORY: Oil Change / Auto Service
Highest-priority buyer concerns:
  1. Exact inclusions — "does this include the filter?" is asked in almost every negative review.
     A precise bullet list (oil type, filter: yes/no, tire rotation: yes/no, fluids: yes/no)
     is the single highest-value addition for an oil change deal page.
  2. No-upsell assurance — upsell complaints are the #1 negative review theme for auto service
     Groupon deals. If the merchant has clean upsell reviews, say so explicitly.
  3. Oil type clarity — many cars require synthetic or synthetic blend. If the deal only covers
     conventional and a surcharge applies for synthetic, this MUST be disclosed upfront.
  4. Wait time / appointment — buyers want to know if they can drive in or must book.
Trust signals that convert: ASE-certified technicians, brand name (Valvoline, etc.), review count.
""",
    },

    "car_wash": {
        "name": "Car Wash / Auto Detailing",
        "groupon_path_keywords": [
            "car wash", "auto wash", "detailing", "detail", "hand wash", "wax",
            "interior cleaning", "ceramic coating",
        ],
        "buyer_signals": [
            "Exact package inclusions (interior? exterior? wax? tire shine?)",
            "Hand wash vs. automated tunnel",
            "Damage/scratch policy",
            "Wait time estimate",
            "Vehicle size restrictions",
            "Add-on upsell risk",
        ],
        "friction_points": [
            "Package inclusions unclear — buyers don't know what they're getting",
            "Scratch/damage concerns — automated tunnels carry risk for some vehicles",
            "No damage policy visible — big anxiety for premium detail packages",
            "Vehicle size (trucks, SUVs) excluded without notice",
            "Wait time long with no appointment option",
        ],
        "research_task": """\

6. CAR WASH/DETAILING–SPECIFIC RESEARCH
   a. EXACT INCLUSIONS — Search "[merchant name] what is included" and visit the merchant website.
      For each package: exterior wash, interior vacuum, window clean, tire shine, wax, deodorizer?
      Hand wash or automated? How long does it take?
   b. DAMAGE POLICY — Search "[merchant name] damage policy" and "[merchant name] reviews scratch".
      Any reports of vehicle damage? What is the merchant's stated damage/liability policy?
   c. VEHICLE SIZE RESTRICTIONS — Search "[merchant name] truck" or "[merchant name] SUV".
      Are oversized vehicles (trucks, vans, lifted vehicles) accepted? Any surcharges?
   d. WAIT TIME — Search "[merchant name] reviews wait" or "[merchant name] appointment".
      Typical wait time? Walk-in or appointment? Any reviews mentioning long waits?
""",
        "optimizer_context": """\

CATEGORY: Car Wash / Auto Detailing
Highest-priority buyer concerns:
  1. Exact package inclusions — the most common review complaint is "I expected X but only got Y."
     A clear line-by-line inclusions list (interior vacuum: yes/no, wax: yes/no, etc.) prevents
     the most common post-visit disappointment.
  2. Hand wash vs. automated — buyers with new or luxury vehicles specifically avoid tunnel washes.
     Stating "hand wash" or "automated tunnel" is a conversion factor for that segment.
  3. Damage policy — for any detailing package, a visible damage/liability statement reduces
     the anxiety that causes buyers to hesitate on premium services.
  4. Vehicle restrictions — undisclosed truck/SUV surcharges or exclusions are a common
     negative review trigger. Disclose them upfront.
Trust signals that convert: detailing photos (before/after), years in business, review count.
""",
    },

    "general": {
        "name": "General",
        "groupon_path_keywords": [],
        "buyer_signals": [
            "Value vs. direct booking",
            "What's included",
            "Merchant reputation",
        ],
        "friction_points": [
            "Unclear inclusions",
            "Missing pricing context",
        ],
        "research_task": "",
        "optimizer_context": "",
    },
}


# ---------------------------------------------------------------------------
# Category detection
# ---------------------------------------------------------------------------

def detect_category_key(category_path: list[str]) -> str:
    """
    Map a Groupon category_path list (e.g. ['Local', 'Beauty And Spas', 'Spa', 'Day Spa'])
    to one of our category keys.  Returns 'general' if no match is found.
    """
    path_lower = " ".join(category_path).lower()
    for key, cfg in CATEGORIES.items():
        if key == "general":
            continue
        if any(kw in path_lower for kw in cfg["groupon_path_keywords"]):
            return key
    return "general"


def get_category(key: str) -> dict:
    """Return the config for a category key, falling back to 'general'."""
    return CATEGORIES.get(key, CATEGORIES["general"])
