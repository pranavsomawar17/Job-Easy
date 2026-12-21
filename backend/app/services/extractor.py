"""Deep job page fetching, structured metadata parsing, and field/compensation extraction.

Handles live HTTP enrichment (JSON-LD JobPosting, OpenGraph, main DOM extraction,
and career-hub link discovery) plus comprehensive deterministic extraction of
monthly stipends, annual CTC/LPA packages, location, work mode, domain, skills,
eligibility, PPO status, dates, and authentic company attribution.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.core.config import settings
from app.data.company_registry import (
    AGGREGATOR_DOMAINS,
    NOISE_DOMAINS,
    PUBLIC_ATS_DOMAINS,
    TARGET_COMPANIES,
)

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 HireHuntBot/1.0"
)

INDIA_TERMS = (
    "india", "bharat", "pune", "mumbai", "bengaluru", "bangalore", "hyderabad",
    "delhi", "new delhi", "ncr", "gurugram", "gurgaon", "noida", "chennai",
    "kolkata", "ahmedabad", "jaipur", "kochi", "indore", "nagpur", "chandigarh",
    "coimbatore", "thiruvananthapuram", "trivandrum", "bhubaneswar", "surat",
    "vadodara", "visakhapatnam", "mysuru", "mysore", "remote india", "pan india",
    "maharashtra", "karnataka", "telangana", "tamil nadu", "uttar pradesh",
)

INDIAN_CITY_CANONICAL = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "pune": "Pune",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "hyderabad": "Hyderabad",
    "gurugram": "Gurugram",
    "gurgaon": "Gurugram",
    "noida": "Noida",
    "greater noida": "Noida",
    "new delhi": "New Delhi",
    "delhi": "Delhi NCR",
    "delhi ncr": "Delhi NCR",
    "ncr": "Delhi NCR",
    "chennai": "Chennai",
    "madras": "Chennai",
    "kolkata": "Kolkata",
    "calcutta": "Kolkata",
    "ahmedabad": "Ahmedabad",
    "jaipur": "Jaipur",
    "kochi": "Kochi",
    "cochin": "Kochi",
    "indore": "Indore",
    "nagpur": "Nagpur",
    "chandigarh": "Chandigarh",
    "coimbatore": "Coimbatore",
    "thiruvananthapuram": "Thiruvananthapuram",
    "trivandrum": "Thiruvananthapuram",
    "bhubaneswar": "Bhubaneswar",
    "surat": "Surat",
    "vadodara": "Vadodara",
    "visakhapatnam": "Visakhapatnam",
    "vizag": "Visakhapatnam",
    "mysuru": "Mysuru",
    "mysore": "Mysuru",
    "mohali": "Mohali",
    "pan india": "PAN India",
}

FOREIGN_TERMS = (
    "united states", "usa", "u.s.", "united kingdom", "uk", "canada", "australia",
    "germany", "france", "singapore", "ireland", "netherlands", "switzerland",
    "poland", "uae", "dubai", "new york", "california", "san francisco", "seattle",
    "austin", "boston", "chicago", "london", "toronto", "vancouver", "sydney",
    "melbourne", "berlin", "munich", "paris", "tokyo", "japan", "brazil", "mexico",
    "spain", "italy", "sweden", "norway", "israel", "tel aviv", "hong kong",
    "sunnyvale", "mountain view", "palo alto", "menlo park", "redmond", "san jose",
    "santa clara", "san mateo", "cupertino", "bellevue", "atlanta", "dallas",
    "houston", "denver", "los angeles", "zurich", "amsterdam", "dublin", "warsaw",
    "krakow", "lisbon", "madrid", "mexico city", "sao paulo",
)

COUNTRY_ALIASES = {
    "india": {"india", "in", "ind", "bharat"},
    "united states": {"united states", "united states of america", "usa", "us"},
    "united kingdom": {"united kingdom", "uk", "gb", "gbr"},
    "canada": {"canada", "ca", "can"},
    "australia": {"australia", "au", "aus"},
}

SECOND_LEVEL_COUNTRY_TLDS = {"co", "com", "org", "net", "edu", "gov", "ac", "in"}

# Domains that actively block raw HTTP scrapers with authwalls/403/999; skip live HTML fetch
# and rely on search snippet / raw_content or ATS APIs.
SKIP_HTML_FETCH_DOMAINS = {
    "linkedin.com", "glassdoor.com", "glassdoor.co.in", "indeed.com",
    "indeed.co.in", "naukri.com", "ambitionbox.com", "foundit.in",
}

CLOSED_MARKERS = (
    "no longer accepting applications",
    "job is no longer available",
    "position has been filled",
    "this job has expired",
    "this job is closed",
    "requisition has been closed",
    "application deadline has passed",
    "job posting has closed",
    "role is no longer open",
    "applications are closed",
    "sorry, we couldn't find that job",
    "the job you are looking for is no longer open",
)

# Normalized skill taxonomy: canonical display name -> list of regex patterns
SKILL_PATTERNS: list[tuple[str, str]] = [
    ("Python", r"(?<![a-z0-9])python(?![a-z0-9])"),
    ("Java", r"(?<![a-z0-9])java(?![a-z0-9])"),
    ("C++", r"(?<![a-z0-9])c\+\+(?![a-z0-9+#])"),
    ("C#", r"(?<![a-z0-9])c#(?![a-z0-9])"),
    ("C", r"(?<![a-z0-9])c(?:\s+programming|\s+language)(?![a-z0-9])|(?<![a-z0-9+#])c(?=\s*[,/&]\s*(?:c\+\+|java|python|sql|go|rust|javascript))|(?:\b(?:python|java|sql|c\+\+|go|rust|javascript)\s*[,/&]\s*)c(?![a-z0-9+#])|\b(?:languages?|skills?)\s*:\s*c(?![a-z0-9+#])"),
    ("Go", r"(?<![a-z0-9])golang(?![a-z0-9])|\bgo\s+(?:programming|developer|engineer|backend|services|lang)\b"),
    ("Rust", r"(?<![a-z0-9])rust(?![a-z0-9])"),
    ("JavaScript", r"(?<![a-z0-9])(?:javascript|js)(?![a-z0-9])"),
    ("TypeScript", r"(?<![a-z0-9])(?:typescript|ts)(?![a-z0-9])"),
    ("SQL", r"(?<![a-z0-9])(?:sql|mysql|sqlite|t-sql|pl/sql)(?![a-z0-9])"),
    ("PostgreSQL", r"(?<![a-z0-9])(?:postgresql|postgres)(?![a-z0-9])"),
    ("MongoDB", r"(?<![a-z0-9])mongodb(?![a-z0-9])"),
    ("Redis", r"(?<![a-z0-9])redis(?![a-z0-9])"),
    ("React", r"(?<![a-z0-9])react(?:\.js|js)?(?![a-z0-9])"),
    ("Next.js", r"(?<![a-z0-9])next(?:\.js|js)(?![a-z0-9])"),
    ("Angular", r"(?<![a-z0-9])angular(?:\.js|js)?(?![a-z0-9])"),
    ("Vue.js", r"(?<![a-z0-9])vue(?:\.js|js)?(?![a-z0-9])"),
    ("HTML/CSS", r"(?<![a-z0-9])(?:html5?|css3?|tailwind\s*css)(?![a-z0-9])"),
    ("Node.js", r"(?<![a-z0-9])node(?:\.js|js)(?![a-z0-9])"),
    ("Express.js", r"(?<![a-z0-9])express(?:\.js|js)?(?=\s|,|/|\b)"),
    ("FastAPI", r"(?<![a-z0-9])fastapi(?![a-z0-9])"),
    ("Django", r"(?<![a-z0-9])django(?![a-z0-9])"),
    ("Flask", r"(?<![a-z0-9])flask(?![a-z0-9])"),
    ("Spring Boot", r"(?<![a-z0-9])spring\s*boot(?![a-z0-9])"),
    (".NET", r"(?<![a-z0-9])\.net(?:\s*core)?(?![a-z0-9])"),
    ("GraphQL", r"(?<![a-z0-9])graphql(?![a-z0-9])"),
    ("REST API", r"(?<![a-z0-9])rest(?:ful)?\s*apis?(?![a-z0-9])"),
    ("Microservices", r"(?<![a-z0-9])microservices?(?![a-z0-9])"),
    ("Android", r"(?<![a-z0-9])android(?![a-z0-9])"),
    ("Kotlin", r"(?<![a-z0-9])kotlin(?![a-z0-9])"),
    ("Flutter", r"(?<![a-z0-9])flutter(?![a-z0-9])"),
    ("React Native", r"(?<![a-z0-9])react\s+native(?![a-z0-9])"),
    ("iOS / Swift", r"(?<![a-z0-9])(?:swift|swiftui|ios\s+development|ios\s+sdk)(?![a-z0-9])"),
    ("Machine Learning", r"(?<![a-z0-9])(?:machine\s+learning|scikit-learn|sklearn|ml\s+models?)(?![a-z0-9])"),
    ("Deep Learning", r"(?<![a-z0-9])(?:deep\s+learning|neural\s+networks?)(?![a-z0-9])"),
    ("PyTorch", r"(?<![a-z0-9])pytorch(?![a-z0-9])"),
    ("TensorFlow", r"(?<![a-z0-9])tensorflow(?![a-z0-9])"),
    ("NLP / LLM", r"(?<![a-z0-9])(?:nlp|natural\s+language\s+processing|llms?|large\s+language\s+models?|generative\s+ai|genai|langchain|rag)(?![a-z0-9])"),
    ("Computer Vision", r"(?<![a-z0-9])(?:computer\s+vision|opencv)(?![a-z0-9])"),
    ("Pandas / NumPy", r"(?<![a-z0-9])(?:pandas|numpy)(?![a-z0-9])"),
    ("Data Science", r"(?<![a-z0-9])data\s+science(?![a-z0-9])"),
    ("Data Analytics", r"(?<![a-z0-9])(?:data\s+analytics|data\s+analysis|tableau)(?![a-z0-9])"),
    ("Power BI", r"(?<![a-z0-9])power\s*bi(?![a-z0-9])"),
    ("Excel", r"(?<![a-z0-9])(?:ms\s+excel|microsoft\s+excel|excel)(?![a-z0-9])"),
    ("Spark / Kafka", r"(?<![a-z0-9])(?:apache\s+spark|pyspark|kafka|airflow|snowflake|databricks)(?![a-z0-9])"),
    ("AWS", r"(?<![a-z0-9])(?:aws|amazon\s+web\s+services)(?![a-z0-9])"),
    ("Azure", r"(?<![a-z0-9])(?:azure|microsoft\s+azure)(?![a-z0-9])"),
    ("GCP", r"(?<![a-z0-9])(?:gcp|google\s+cloud)(?![a-z0-9])"),
    ("Docker", r"(?<![a-z0-9])docker(?![a-z0-9])"),
    ("Kubernetes", r"(?<![a-z0-9])(?:kubernetes|k8s)(?![a-z0-9])"),
    ("Terraform", r"(?<![a-z0-9])terraform(?![a-z0-9])"),
    ("Linux", r"(?<![a-z0-9])linux(?![a-z0-9])"),
    ("Git", r"(?<![a-z0-9])(?:git|github|gitlab)(?![a-z0-9])"),
    ("CI/CD", r"(?<![a-z0-9])(?:ci/cd|ci-cd|jenkins|github\s+actions)(?![a-z0-9])"),
    ("DSA / Algorithms", r"(?<![a-z0-9])(?:data\s+structures|algorithms|dsa|oops?|object[- ]oriented)(?![a-z0-9])"),
    ("Selenium / Playwright", r"(?<![a-z0-9])(?:selenium|playwright|cypress|junit|pytest)(?![a-z0-9])"),
    ("Figma / UI-UX", r"(?<![a-z0-9])(?:figma|ui/ux|wireframing|prototyping)(?![a-z0-9])"),
    ("Cybersecurity", r"(?<![a-z0-9])(?:cybersecurity|penetration\s+testing|owasp|appsec|infosec)(?![a-z0-9])"),
    ("Embedded / VLSI", r"(?<![a-z0-9])(?:embedded\s+systems?|firmware|verilog|vlsi|rtos|microcontroller)(?![a-z0-9])"),
]

COMPILED_SKILL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (name, re.compile(pat, re.I)) for name, pat in SKILL_PATTERNS
]


def host_matches(host: str, domain: str) -> bool:
    host = (host or "").lower().removeprefix("www.")
    domain = (domain or "").lower().removeprefix("www.")
    return host == domain or host.endswith("." + domain)


def is_aggregator_host(host: str) -> bool:
    return any(host_matches(host, d) for d in AGGREGATOR_DOMAINS)


def is_noise_host(host: str) -> bool:
    return any(host_matches(host, d) for d in NOISE_DOMAINS)


def is_public_ats_host(host: str) -> bool:
    return any(host_matches(host, d) for d in PUBLIC_ATS_DOMAINS)


def classify_source_tier(
    url: str,
    company_hint: dict | None = None,
    company_name: str | None = None,
) -> str:
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    if is_aggregator_host(host):
        return "third_party"
    if is_public_ats_host(host):
        return "company_ats"
    if company_hint:
        domains = [company_hint.get("domain", ""), *(company_hint.get("extra_domains") or [])]
        if any(d and host_matches(host, d) for d in domains):
            return "official_company"
        return "third_party"
    if company_name:
        stem = re.sub(r"[^a-z0-9]", "", _clean_registrable_name(host).lower())
        comp = re.sub(r"[^a-z0-9]", "", company_name.lower())
        if stem and comp and stem not in comp and comp not in stem:
            return "third_party"
    return "official_company"


def normalise_country(value: str | None) -> str | None:
    if not value:
        return None
    raw = re.sub(r"[^a-z ]", " ", value.lower()).strip()
    tokens = set(raw.split())
    for canonical, aliases in COUNTRY_ALIASES.items():
        if raw in aliases or tokens.intersection(aliases):
            return canonical.title()
    if raw in {"in", "ind", "bharat"}:
        return "India"
    return value.strip()


def _has_foreign_marker(text: str) -> bool:
    low = (text or "").lower()
    if any(re.search(rf"\b{re.escape(term)}\b", low) for term in FOREIGN_TERMS):
        return True
    if re.search(r",\s*(?:tx|ca|ny|wa|ma|il|ga|nc|va|co|fl|nj|pa|uk|usa|us)\b", low):
        return True
    return False


def india_relevant(location: str | None, content: str, title: str = "") -> bool:
    loc = (location or "").strip().lower()
    t_low = (title or "").strip().lower()
    text = f"{title} {content or ''}".lower()

    # Reject if job title explicitly targets a foreign city/state without mentioning India
    if _has_foreign_marker(t_low) and not any(re.search(rf"\b{re.escape(term)}\b", t_low) for term in INDIA_TERMS):
        return False

    # Reject explicit foreign country prefixes like "(USA) IN INDIANAPOLIS" before checking "IN"
    if _has_foreign_marker(loc) and not re.search(r"\bindia\b", loc):
        return False

    # Reject ISO foreign country-code lists like "YE; IQ; SA"
    if loc and re.fullmatch(r"[a-z]{2}(?:\s*[;,/|]\s*[a-z]{2})+", loc):
        codes = re.split(r"\s*[;,/|]\s*", loc)
        return "in" in codes

    if loc in {"in", "ind", "india", "bharat"} or re.search(r"(?:^|[,\s/|-])(?:in|ind)(?:$|[,\s/|-])", loc):
        return True
    if any(re.search(rf"\b{re.escape(term)}\b", loc) for term in INDIA_TERMS):
        return True

    # Specific non-Indian city that wasn't caught by FOREIGN_TERMS (e.g., "Prague", "Austin")
    generic_locs = {"", "not specified", "none", "null", "n/a", "remote", "work from home", "wfh", "anywhere", "in-office", "hybrid", "onsite", "on-site", "multiple", "multiple locations", "global"}
    is_remote_loc = any(term in loc for term in ("remote", "work from home", "wfh", "anywhere"))
    if is_remote_loc:
        if any(re.search(rf"\b{re.escape(f)}\b", loc) for f in ("us only", "usa only", "north america", "emea", "latam", "uk only", "europe only")):
            return False
        return any(re.search(rf"\b{re.escape(term)}\b", text) for term in ("india", "indian residents", "based in india", "within india", "india remote", "remote india", "ist", "bengaluru", "pune", "mumbai", "hyderabad"))
    if loc not in generic_locs:
        # Concrete non-Indian location string (not matching any India term) -> reject!
        return False

    if re.search(r"\bremote\s*[-–(]?\s*(?:us|usa|uk|canada|europe|emea|latam)\b", text) and not re.search(r"\bindia\b", text):
        return False
    # For generic/In-Office locations, check title + first 2000 chars (avoid company global office footers!)
    head_text = f"{t_low} {(content or '')[:2000].lower()}"
    return any(re.search(rf"\b{re.escape(term)}\b", head_text) for term in INDIA_TERMS)


def clean_job_title(raw_title: str, company_name: str | None = None) -> str:
    title = re.sub(r"\s+", " ", (raw_title or "")).strip()
    # Remove common trailing portal/site suffixes.
    title = re.split(
        r"\s+[|\-–—]\s+(?:LinkedIn|Internshala|Naukri(?:\.com)?|Indeed|Glassdoor|Wellfound|Unstop|Foundit|Shine|Instahyre|Cutshort|Greenhouse|Lever|Workday|SmartRecruiters|Careers?|Official\s+Site|Apply\s+Now|Job\s+Description).*$",
        title,
        maxsplit=1,
        flags=re.I,
    )[0].strip()
    # Remove trailing Req IDs like "(Req ID: 12345)" or "[JR-1234]"
    title = re.sub(r"\s*[\[(](?:req(?:uisition)?|job)?\s*(?:id|code)?\s*[:#-]?\s*[a-z0-9-]{3,18}[\])]\s*$", "", title, flags=re.I).strip()
    if company_name:
        escaped = re.escape(company_name.strip())
        title = re.sub(rf"\s+(?:at|@|\-|–|\|)\s+{escaped}\s*$", "", title, flags=re.I).strip()
        title = re.sub(rf"^{escaped}\s+(?:is\s+hiring|hiring)\s*[:\-–]?\s*", "", title, flags=re.I).strip()
    return (title or raw_title or "Opportunity")[:255]


def _clean_registrable_name(host: str) -> str:
    host = host.lower().removeprefix("www.")
    for prefix in ("careers.", "jobs.", "career.", "apply.", "hire.", "talent.", "recruiting.", "ibegin."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    parts = [p for p in host.split(".") if p]
    if not parts:
        return "Company"
    # Strip multi-part country suffixes like .co.in, .com.au, .co.uk, .org.in
    if len(parts) >= 3 and parts[-2] in SECOND_LEVEL_COUNTRY_TLDS and len(parts[-1]) == 2:
        core = parts[-3]
    elif len(parts) >= 2:
        core = parts[-2]
    else:
        core = parts[0]
    if core in {"co", "com", "org", "net"} and len(parts) >= 2:
        core = parts[0]
    return core.replace("-", " ").replace("_", " ").strip().title() or "Company"


def _extract_company_from_title_or_text(title: str, content: str) -> str | None:
    # Patterns like "Software Engineer Intern at Razorpay", "Backend Intern - Flipkart | LinkedIn"
    cleaned = re.split(r"\s+[|]\s+(?:LinkedIn|Internshala|Naukri|Indeed|Wellfound|Unstop|Glassdoor).*$", title, flags=re.I)[0].strip()
    patterns = [
        r"\bat\s+([A-Z][A-Za-z0-9&.\- ]{1,45})(?:\s*[\(\|,\-–]|$)",
        r"^([A-Z][A-Za-z0-9&.\- ]{1,40})\s+(?:is\s+hiring|hiring|careers)\b",
        r"\s+[-–—]\s+([A-Z][A-Za-z0-9&.\- ]{1,40})$",
    ]
    for pat in patterns:
        m = re.search(pat, cleaned)
        if m:
            candidate = m.group(1).strip(" -|.,")
            low = candidate.lower()
            if (
                len(candidate) >= 2
                and not any(agg.split(".")[0] == low for agg in AGGREGATOR_DOMAINS)
                and low not in {"india", "remote", "hybrid", "onsite", "pune", "bengaluru", "bangalore", "mumbai", "hyderabad", "intern", "internship", "full time", "fresher", "work from home", "careers", "jobs"}
            ):
                return candidate
    m2 = re.search(r"(?:About|Join)\s+([A-Z][A-Za-z0-9&.\- ]{2,40})(?:\s+is\s+|\s+we\s+|[,.:])", content or "")
    if m2:
        cand = m2.group(1).strip()
        if cand.lower() not in {"the company", "our team", "us", "the team"}:
            return cand
    return None


def match_company_in_registry(url: str, title: str = "", content: str = "") -> dict | None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    url_l = url.lower()
    for entry in TARGET_COMPANIES:
        domains = [entry["domain"], *(entry.get("extra_domains") or [])]
        for d in domains:
            if "/" in d:
                d_host, d_path = d.split("/", 1)
                if host_matches(host, d_host) and parsed.path.lower().startswith("/" + d_path.lower()):
                    return entry
            elif host_matches(host, d):
                return entry
        ats = entry.get("ats") or {}
        board = (ats.get("board") or "").lower()
        tenant = (ats.get("tenant") or "").lower()
        if board and (f"/{board}" in url_l or (tenant and host.startswith(f"{tenant}."))):
            return entry
    # Only match title on ATS or aggregator URLs — never scan arbitrary body text so unrelated
    # articles or ATS boards for other firms aren't falsely attributed to Amazon/Google/TCS.
    if is_public_ats_host(host) or is_aggregator_host(host):
        t_low = (title or "").lower()
        for entry in TARGET_COMPANIES:
            names = [entry["name"], *(entry.get("aliases") or [])]
            if any(re.search(rf"\b{re.escape(n.lower())}\b", t_low) for n in names if len(n) >= 3):
                return entry
    return None


def resolve_company_identity(
    url: str,
    title: str = "",
    content: str = "",
    company_hint: dict | None = None,
    structured_org: str | None = None,
) -> tuple[str, str | None, str | None, dict | None]:
    """Return (company_name, website, careers_url, matched_registry_entry)."""
    registry = company_hint or match_company_in_registry(url, title, content)
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    path_parts = [p for p in parsed.path.split("/") if p]

    if registry:
        return (
            registry["name"],
            f"https://{registry['domain']}",
            registry.get("careers_url"),
            registry,
        )

    if structured_org:
        org_clean = structured_org.strip()[:120]
        if org_clean and not any(agg.split(".")[0] in org_clean.lower() for agg in AGGREGATOR_DOMAINS):
            website = None if is_aggregator_host(host) or is_public_ats_host(host) else f"{parsed.scheme}://{parsed.netloc}"
            return org_clean, website, url if not is_aggregator_host(host) else None, None

    # Extract authentic company slug from ATS URLs
    if is_public_ats_host(host):
        slug = None
        if host.endswith("greenhouse.io") and path_parts:
            slug = path_parts[0]
        elif host == "jobs.lever.co" and path_parts:
            slug = path_parts[0]
        elif host == "jobs.ashbyhq.com" and path_parts:
            slug = path_parts[0]
        elif host == "jobs.smartrecruiters.com" and path_parts:
            slug = path_parts[0]
        elif host == "apply.workable.com" and path_parts:
            slug = path_parts[0]
        elif "myworkdayjobs.com" in host or host.endswith("recruitee.com"):
            slug = host.split(".")[0]
        elif "darwinbox" in host or "zohorecruit" in host or "keka.com" in host:
            slug = host.split(".")[0]
        if slug and slug.lower() not in {"jobs", "careers", "apply", "en-us", "boards"}:
            name = slug.replace("-", " ").replace("_", " ").strip().title()
            return name, None, url, None

    # For 3rd-party aggregators, extract the actual hiring company from title/text
    if is_aggregator_host(host):
        extracted = _extract_company_from_title_or_text(title, content)
        if extracted:
            return extracted, None, None, None
        return "Hiring Employer (via Job Board)", None, None, None

    return _clean_registrable_name(host), f"{parsed.scheme}://{parsed.netloc}", url, None


# ---------------------------------------------------------------------------
# Compensation Extraction (Monthly/Internship Stipend + Annual CTC / Package)
# ---------------------------------------------------------------------------

_NUMBER_RE = r"(?:\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)"

_CTC_CONTEXT_RE = re.compile(
    r"\b(?:ctc|lpa|lakhs?\s+per\s+annum|lac\s+per\s+annum|annual\s+(?:ctc|salary|package|compensation|pay)|"
    r"per\s+annum|p\.?\s*a\.?|/\s*(?:year|yr|annum)|per\s+year|yearly|ppo\s+(?:ctc|package)|package)\b",
    re.I,
)
_STIPEND_CONTEXT_RE = re.compile(
    r"\b(?:stipend|remuneration|allowance|pocket\s+money|per\s+month|p\.?\s*m\.?|monthly|a\s+month|per\s+week|weekly)\b|"
    r"/\s*(?:month|mo|mth|week|wk)\b",
    re.I,
)
_GENERAL_PAY_RE = re.compile(
    r"\b(?:stipend|salary|remuneration|compensation|pay\s*(?:range|:|of|is)|ctc|package|lpa|per\s+month|/\s*mo(?:nth)?|p\.?\s*m\.?|monthly|per\s+annum|p\.?\s*a\.?|/\s*year|annually)\b",
    re.I,
)


def _scale_amount(raw: str, suffix: str) -> int:
    value = float(raw.replace(",", ""))
    suf = (suffix or "").strip().lower()
    if suf in {"k"}:
        value *= 1000
    elif suf in {"l", "lac", "lacs", "lakh", "lakhs", "lpa"}:
        value *= 100000
    elif suf in {"cr", "crore", "crores"}:
        value *= 10000000
    return int(round(value))


def _looks_like_false_positive(amount: int, raw: str, has_currency: bool, has_unit_suffix: bool, local_ctx: str) -> bool:
    low = local_ctx.lower()
    # Reject calendar years (2015-2035) unless accompanied by an explicit unit suffix (e.g. 20k)
    if not has_unit_suffix and 2010 <= amount <= 2035 and "." not in raw and "," not in raw:
        return True
    if not has_currency and not has_unit_suffix and 1990 <= amount <= 2035:
        if re.search(rf"\b(?:batch|graduat|class\s+of|year|since|founded|in)\b[^.\n]{{0,20}}{amount}", low) or re.search(rf"{amount}[^.\n]{{0,20}}\b(?:batch|passout|graduat|intake|summer|winter)\b", low):
            return True
    # Reject CGPA/percentage/duration/experience/pin-code numbers masquerading as pay
    if re.search(rf"{re.escape(raw)}\s*(?:\+?\s*years?|\+?\s*yrs?|\+?\s*months?|\+?\s*weeks?|%\b|cgpa|gpa|hours?|hrs?|days?|employees?|openings?|vacancies)", low):
        return True
    if not has_unit_suffix and amount < 100 and not has_currency:
        return True
    if not has_unit_suffix and 100000 <= amount <= 999999 and re.search(r"\b(?:pin|pincode|zip|postal|code)\b", low):
        return True
    return False


def _detect_currency(text: str) -> str | None:
    low = text.lower()
    if re.search(r"₹|\binr\b|\brs\.?\s*\d|\brs\.?\b|rupees|\blpa\b|\blakh", low):
        return "INR"
    if re.search(r"\$|\busd\b|us\s+dollars?", low):
        return "USD"
    if re.search(r"€|\beur\b|euros?", low):
        return "EUR"
    if re.search(r"£|\bgbp\b", low):
        return "GBP"
    return None


def _parse_structured_salary(structured_salary: dict | None) -> dict:
    if not isinstance(structured_salary, dict) or not structured_salary:
        return {}
    currency = structured_salary.get("currency")
    unit = str(structured_salary.get("unitText") or structured_salary.get("interval") or "").upper()
    val = structured_salary.get("value")
    if isinstance(val, dict):
        min_v = val.get("minValue") or val.get("value")
        max_v = val.get("maxValue") or min_v
        unit = str(val.get("unitText") or unit).upper()
    else:
        min_v = structured_salary.get("min") or structured_salary.get("minValue") or (val if isinstance(val, (int, float)) else None)
        max_v = structured_salary.get("max") or structured_salary.get("maxValue") or min_v
    if min_v is None:
        return {}
    try:
        min_i = int(round(float(min_v)))
        max_i = int(round(float(max_v))) if max_v is not None else min_i
    except (TypeError, ValueError):
        return {}
    if min_i <= 0 or max_i <= 0 or max_i > 50_000_000:
        return {}
    if max_i < min_i:
        min_i, max_i = max_i, min_i
    is_yearly = any(k in unit for k in ("YEAR", "ANNUM", "ANNUAL"))
    is_weekly = "WEEK" in unit
    cur = (currency or "INR").upper()[:10]
    if is_yearly:
        return {
            "ctc_min": min_i,
            "ctc_max": max_i,
            "ctc_currency": cur,
            "ctc_evidence": f"Structured salary: {cur} {min_i:,}–{max_i:,} / year",
        }
    if max_i > 1_000_000:
        return {}
    return {
        "stipend_min": min_i,
        "stipend_max": max_i,
        "currency": cur,
        "stipend_period": "weekly" if is_weekly else "monthly",
        "stipend_evidence": f"Structured compensation: {cur} {min_i:,}–{max_i:,} / {'week' if is_weekly else 'month'}",
    }


def extract_compensation(
    content: str,
    title: str = "",
    structured_salary: dict | None = None,
    employment_type: str | None = None,
) -> dict[str, Any]:
    """Extract both monthly/internship stipend AND annual CTC/LPA package accurately."""
    text = f"{title}\n{content or ''}"
    low = text.lower()

    unpaid = bool(re.search(
        r"\b(unpaid|without (?:any )?stipend|no stipend|zero stipend|not paid|without compensation|no monetary compensation|honorarium\s*:\s*nil)\b",
        low,
    ))
    explicit_undisclosed = bool(re.search(
        r"(?:stipend|salary|ctc|compensation|package)\s+(?:is\s+)?(?:not disclosed|not mentioned|not specified|confidential|will be discussed|negotiable|as per industry)",
        low,
    ))

    # 1. Start with structured JSON-LD / ATS salary if present
    structured = _parse_structured_salary(structured_salary)

    # 2. Extract explicit LPA / CTC / Annual Salary matches first (so they don't pollute monthly stipends)
    ctc_candidates: list[tuple[int, int, str, str]] = []  # (min, max, currency, evidence)
    lpa_range_re = re.compile(
        rf"(?:(?P<pre>ctc|package|salary|compensation|ppo\s*(?:ctc|package)?|annual\s*(?:ctc|package|salary)|offer)\s*[:\-–isof\s]{{0,18}})?"
        rf"(?P<cur>₹|rs\.?\s*|inr\s*)?(?P<min>{_NUMBER_RE})\s*(?P<min_s>lpa|lakhs?|lacs?|l\b)?\s*"
        rf"(?:(?:[-–—]|to)\s*(?P<cur2>₹|rs\.?\s*|inr\s*)?(?P<max>{_NUMBER_RE})\s*(?P<max_s>lpa|lakhs?|lacs?|l\b)?)?"
        rf"(?:\s*(?P<unit>lpa|lakhs?\s*(?:per\s+annum|p\.?\s*a\.?|pa)|lacs?\s*(?:per\s+annum|p\.?\s*a\.?)|per\s+annum|p\.?\s*a\.?|/\s*(?:year|yr|annum)|annually|per\s+year))?",
        re.I,
    )

    for m in lpa_range_re.finditer(text):
        start, end = m.span()
        ctx = text[max(0, start - 70):min(len(text), end + 70)]
        min_s = (m.group("min_s") or "").lower()
        max_s = (m.group("max_s") or "").lower()
        unit = (m.group("unit") or "").lower()
        pre = (m.group("pre") or "").lower()
        has_lpa_unit = any(u in (min_s + " " + max_s + " " + unit) for u in ("lpa", "lakh", "lac", "per annum", "p.a", "pa", "/year", "/yr", "/annum", "annually", "per year")) or (min_s == "l" or max_s == "l")
        if not has_lpa_unit and not _CTC_CONTEXT_RE.search(ctx):
            continue
        # Ensure at least one LPA/annual marker exists; avoid capturing plain monthly stipends
        if _STIPEND_CONTEXT_RE.search(text[max(0, start - 35):min(len(text), end + 35)]) and not has_lpa_unit and "ctc" not in pre:
            continue
        raw_min = m.group("min")
        raw_max = m.group("max")
        # Determine multiplier: if 'lpa'/'lakh'/'lac'/'l' appears at the end of a range like "6 - 8 LPA", apply to BOTH!
        shared_unit = max_s or min_s or ("lpa" if "lpa" in unit else "lakh" if ("lakh" in unit or "lac" in unit) else "")
        eff_min_s = min_s or (shared_unit if shared_unit in {"lpa", "l", "lac", "lacs", "lakh", "lakhs"} else "")
        eff_max_s = max_s or shared_unit

        has_cur = bool(m.group("cur") or m.group("cur2"))
        val_min = _scale_amount(raw_min, eff_min_s)
        val_max = _scale_amount(raw_max, eff_max_s) if raw_max else val_min

        # Handle "CTC: ₹6,00,000 - ₹8,00,000" or "CTC: 8.5 - 12" (bare small numbers next to CTC/LPA!)
        if not eff_min_s and 1 <= val_min <= 120 and ("ctc" in pre or "lpa" in ctx.lower() or "package" in pre):
            if "lpa" in ctx.lower() or "lakh" in ctx.lower() or "lac" in ctx.lower():
                val_min = int(round(float(raw_min.replace(",", "")) * 100000))
                val_max = int(round(float(raw_max.replace(",", "")) * 100000)) if raw_max else val_min
            else:
                continue

        if val_max < val_min:
            val_min, val_max = val_max, val_min
        cur = _detect_currency(text[max(0, start - 20):min(len(text), end + 20)]) or _detect_currency(ctx) or "INR"
        if re.match(r"\s*(?:billion|million|trillion|bn|mn)\b", text[end:end + 16], re.I):
            continue
        if cur == "INR" and not (120000 <= val_min <= 50000000 and val_max <= 50000000):
            continue
        if cur in {"USD", "EUR", "GBP"} and not (15000 <= val_min <= 2000000 and val_max <= 2000000):
            continue
        if _looks_like_false_positive(val_min, raw_min, has_cur, bool(eff_min_s), ctx):
            continue
        evidence = text[max(0, start - 80):min(len(text), end + 80)].strip()
        ctc_candidates.append((val_min, val_max, cur, evidence))

    # Also catch USD/EUR annual salaries like "$90k - $120k/year" or "$110,000 per year"
    usd_annual_re = re.compile(
        rf"(?P<cur>\$|€|£|usd\s*|eur\s*|gbp\s*)(?P<min>{_NUMBER_RE})\s*(?P<min_k>k)?\s*"
        rf"(?:(?:[-–—]|to)\s*(?P<cur2>\$|€|£|usd\s*|eur\s*|gbp\s*)?(?P<max>{_NUMBER_RE})\s*(?P<max_k>k)?)?"
        rf"\s*(?:per\s+year|/\s*yr|/\s*year|annually|per\s+annum|p\.?\s*a\.?)",
        re.I,
    )
    for m in usd_annual_re.finditer(text):
        start, end = m.span()
        if re.match(r"\s*(?:billion|million|trillion|bn|mn)\b", text[end:end + 16], re.I):
            continue
        val_min = _scale_amount(m.group("min"), m.group("min_k") or m.group("max_k") or "")
        val_max = _scale_amount(m.group("max"), m.group("max_k") or m.group("min_k") or "") if m.group("max") else val_min
        if val_max < val_min:
            val_min, val_max = val_max, val_min
        if not (10000 <= val_min <= 2000000 and val_max <= 2000000):
            continue
        cur = _detect_currency(m.group(0)) or "USD"
        ctc_candidates.append((val_min, val_max, cur, text[max(0, start - 80):min(len(text), end + 80)].strip()))

    # 3. Extract Stipend / Monthly / Weekly / One-time amounts (excluding spans clearly marked as annual CTC/LPA)
    stipend_candidates: list[tuple[int, int, int, str, str | None]] = []  # (value, start, end, currency, period_hint)
    amount_re = re.compile(
        rf"(?:(?P<c1>₹|rs\.?\s*|inr\s*|\$|usd\s*|€|eur\s*|£|gbp\s*)(?P<a>{_NUMBER_RE})\s*(?P<ak>k|lakh|lakhs|lac|lacs|l\b)?)"
        rf"|(?:(?P<b>{_NUMBER_RE})\s*(?P<bk>k|lakh|lakhs|lac|lacs)?\s*(?P<c2>inr|rs\.?|rupees|usd|eur|gbp))",
        re.I,
    )
    for m in amount_re.finditer(text):
        start, end = m.span()
        local = text[max(0, start - 95):min(len(text), end + 95)]
        near = text[max(0, start - 30):min(len(text), end + 35)]
        # Skip if this exact number is an annual CTC / LPA figure
        if re.search(r"\b(?:lpa|per\s+annum|p\.?\s*a\.?|annually|per\s+year|/\s*year|/\s*yr|ctc)\b", near, re.I) and not _STIPEND_CONTEXT_RE.search(near):
            continue
        if not (_STIPEND_CONTEXT_RE.search(local) or _GENERAL_PAY_RE.search(local)):
            continue
        raw = m.group("a") or m.group("b")
        suffix = m.group("ak") or m.group("bk") or ""
        if re.match(r"\s*(?:billion|million|trillion|bn|mn)\b", text[end:end + 16], re.I):
            continue
        val = _scale_amount(raw, suffix)
        cur = _detect_currency(m.group(0)) or _detect_currency(local) or "INR"
        if _looks_like_false_positive(val, raw, True, bool(suffix), local):
            continue
        # If an INR figure has no 'per month' and is >= 250,000, it's an annual CTC (unless <= 500k AND explicitly says 'per month')
        explicit_monthly = bool(re.search(r"per\s*month|/\s*mo(?:nth)?|monthly|p\.?\s*m\.?\b|pm\b", near, re.I))
        if cur == "INR" and val >= 250000 and not explicit_monthly:
            if val <= 50000000:
                ctc_candidates.append((val, val, cur, local.strip()))
            continue
        if cur == "INR" and not (1500 <= val <= 500000):
            continue
        if cur in {"USD", "EUR", "GBP"} and not (100 <= val <= 30000):
            continue
        period_hint = "monthly" if explicit_monthly else None
        stipend_candidates.append((val, start, end, cur, period_hint))

    # Range tail for currency-prefixed single match: "₹10,000 - 20,000" or "₹10k - 20k"
    if len(stipend_candidates) == 1:
        first_val, first_start, first_end, first_cur, first_period = stipend_candidates[0]
        tail = text[first_end:first_end + 40]
        rm = re.match(rf"\s*(?:[-–—]|to)\s*(?:₹|rs\.?\s*|inr\s*|\$|€|£)?(?P<v>{_NUMBER_RE})\s*(?P<k>k|lakh|lakhs|lac|lacs|l\b)?", tail, re.I)
        if rm:
            upper = _scale_amount(rm.group("v"), rm.group("k") or "")
            max_cap = 500000 if first_cur == "INR" else 30000
            if 100 <= upper <= max_cap:
                stipend_candidates.append((upper, first_end + rm.start(), first_end + rm.end(), first_cur, first_period))

    # Bare amounts without currency near stipend/pay wording: "stipend: 15,000 per month", "stipend 15k-25k"
    if not stipend_candidates:
        bare_re = re.compile(
            rf"(?:stipend|remuneration|allowance|monthly\s+(?:salary|pay)|pay)[^\d₹$\n]{{0,35}}(?P<a>{_NUMBER_RE})\s*(?P<ak>k|lakh|l\b)?"
            rf"(?:\s*(?:[-–—]|to)\s*(?P<b>{_NUMBER_RE})\s*(?P<bk>k|lakh|l\b)?)?"
            rf"|(?P<c>{_NUMBER_RE})\s*(?P<ck>k|lakh)?[^\n]{{0,45}}(?:as\s+)?(?:monthly\s+)?stipend",
            re.I,
        )
        for bare in bare_re.finditer(text):
            start, end = bare.span()
            local = text[max(0, start - 50):min(len(text), end + 60)]
            if re.search(r"\b(?:lpa|ctc|per\s+annum|p\.?\s*a\.?|per\s+year)\b", local, re.I):
                continue
            first = bare.group("a") or bare.group("c")
            first_k = bare.group("ak") or bare.group("ck") or bare.group("bk") or ""
            val1 = _scale_amount(first, first_k)
            if _looks_like_false_positive(val1, first, False, bool(first_k), local):
                continue
            cur = _detect_currency(local) or "INR"
            max_cap = 500000 if cur == "INR" else 30000
            if not ((1500 if cur == "INR" else 100) <= val1 <= max_cap):
                continue
            stipend_candidates.append((val1, start, end, cur, None))
            if bare.group("b"):
                val2 = _scale_amount(bare.group("b"), bare.group("bk") or bare.group("ak") or "")
                if 500 <= val2 <= max_cap:
                    stipend_candidates.append((val2, start, end, cur, None))
            break

    # Resolve stipend min/max
    stipend_min = stipend_max = None
    currency = structured.get("currency")
    stipend_period = structured.get("stipend_period")
    stipend_evidence = structured.get("stipend_evidence")

    if stipend_candidates:
        stipend_min = stipend_candidates[0][0]
        if len(stipend_candidates) > 1 and (
            stipend_candidates[0][1] == stipend_candidates[1][1]
            or stipend_candidates[1][1] == stipend_candidates[0][2]
            or re.search(r"(?:[-–—]|\bto\b)", text[stipend_candidates[0][2]:stipend_candidates[1][1]])
        ):
            stipend_max = stipend_candidates[1][0]
        else:
            stipend_max = stipend_min
        if stipend_max < stipend_min:
            stipend_min, stipend_max = stipend_max, stipend_min
        currency = stipend_candidates[0][3] or currency or "INR"
        _, s0, e0, _, p_hint = stipend_candidates[0]
        stipend_evidence = text[max(0, s0 - 90):min(len(text), e0 + 90)].strip()
        if p_hint:
            stipend_period = p_hint
    elif structured.get("stipend_min") is not None:
        stipend_min = structured["stipend_min"]
        stipend_max = structured["stipend_max"]

    if stipend_min is not None and not stipend_period:
        if re.search(r"per\s*month|/\s*mo(?:nth)?|monthly|a\s+month|\bp\.?\s*m\.?\b", low):
            stipend_period = "monthly"
        elif re.search(r"one[- ]time|total\s+stipend|for\s+the\s+entire\s+internship|lump\s*sum", low):
            stipend_period = "one_time"
        elif re.search(r"per\s*week|/\s*wk|/\s*week|weekly", low):
            stipend_period = "weekly"
        elif re.search(r"per\s*year|/\s*year|per\s*annum|annually|annual\s+salary", low):
            stipend_period = "yearly"
        elif employment_type == "internship" or "stipend" in low:
            stipend_period = "monthly"

    # Resolve CTC min/max
    ctc_min = structured.get("ctc_min")
    ctc_max = structured.get("ctc_max")
    ctc_currency = structured.get("ctc_currency")
    ctc_evidence = structured.get("ctc_evidence")
    if ctc_candidates:
        ctc_min, ctc_max, ctc_currency, ctc_evidence = ctc_candidates[0]

    # Determine status & compensation_type
    explicit_paid = bool(
        stipend_min is not None
        or ctc_min is not None
        or re.search(r"\bpaid\s+(?:internship|role|position|opportunity)\b|stipend\s+(?:provided|offered|will\s+be\s+provided)", low)
    )
    if unpaid and (stipend_min is not None or ctc_min is not None):
        stipend_status = "unclear"
    elif unpaid:
        stipend_status = "unpaid"
    elif explicit_paid:
        stipend_status = "paid"
    elif explicit_undisclosed:
        stipend_status = "undisclosed"
    else:
        stipend_status = "undisclosed"

    if stipend_min is not None and ctc_min is not None:
        comp_type = "both"
    elif stipend_min is not None:
        comp_type = "stipend"
    elif ctc_min is not None:
        comp_type = "ctc"
    elif unpaid:
        comp_type = "unpaid"
    else:
        comp_type = "undisclosed"

    if not stipend_evidence:
        if ctc_evidence:
            stipend_evidence = ctc_evidence
        else:
            for term in ("unpaid", "stipend", "ctc", "lpa", "salary", "compensation", "remuneration", "package"):
                idx = low.find(term)
                if idx >= 0:
                    stipend_evidence = text[max(0, idx - 70):min(len(text), idx + 170)].strip()
                    break

    return {
        "stipend_status": stipend_status,
        "stipend_min": stipend_min,
        "stipend_max": stipend_max,
        "currency": currency or ("INR" if stipend_min is not None else None),
        "stipend_period": stipend_period,
        "stipend_evidence": stipend_evidence,
        "ctc_min": ctc_min,
        "ctc_max": ctc_max,
        "ctc_currency": ctc_currency,
        "ctc_evidence": ctc_evidence,
        "compensation_type": comp_type,
    }


# ---------------------------------------------------------------------------
# Location, Work Mode, Domain, Employment Type, Skills, Eligibility, Dates
# ---------------------------------------------------------------------------

def extract_location(
    raw_location: str | None,
    title: str = "",
    content: str = "",
) -> tuple[str, str]:
    """Extract clean normalized location and country."""
    loc = re.sub(r"\s+", " ", (raw_location or "")).strip()
    if loc.lower() in {"", "not specified", "none", "null", "n/a", "na", "india"}:
        # Try explicit location lines in content/title
        combined = f"{title}\n{content or ''}"
        found_cities: list[str] = []
        # Check labeled location first: "Location: Bengaluru, Karnataka"
        m = re.search(r"(?:job\s+)?location[s]?\s*[:\-]\s*([^\n|;]{2,80})", combined, re.I)
        if m:
            candidate = re.split(
                r"\s+(?:job\s*type|experience|exp\s*needed|duration|salary|stipend|batch|work\s*mode|apply|department|employment)\b|\(",
                m.group(1),
                maxsplit=1,
                flags=re.I,
            )[0]
            candidate = re.sub(r"\s+", " ", candidate).strip(" .,;-")
            if 2 <= len(candidate) <= 60 and not any(bad in candidate.lower() for bad in ("apply", "click", "salary", "stipend", "responsibilit")):
                loc = candidate
        if not loc or loc.lower() in {"not specified", "india"}:
            low = combined.lower()
            for city_key, canonical in INDIAN_CITY_CANONICAL.items():
                if re.search(rf"\b{re.escape(city_key)}\b", low):
                    if canonical not in found_cities:
                        found_cities.append(canonical)
            if found_cities:
                loc = ", ".join(found_cities[:3]) + ", India"
            elif re.search(r"\bremote\b.*\bindia\b|\bindia\b.*\bremote\b|\bremote india\b", low):
                loc = "Remote, India"
            elif re.search(r"\bindia\b", low):
                loc = "India"
            else:
                loc = "Not specified"

    # Normalize common city spellings in existing location
    for old, new in (("Bangalore", "Bengaluru"), ("Gurgaon", "Gurugram"), ("Bombay", "Mumbai")):
        loc = re.sub(rf"\b{old}\b", new, loc, flags=re.I)

    country = "India"
    if not india_relevant(loc, content, title):
        country = normalise_country(loc) or "Other"
    return loc[:255], country


def infer_work_mode(
    location: str | None,
    title: str = "",
    content: str = "",
    structured_workplace: str | None = None,
) -> str | None:
    if structured_workplace:
        sw = structured_workplace.lower()
        if "remote" in sw or "telecommute" in sw:
            return "remote"
        if "hybrid" in sw:
            return "hybrid"
        if "on-site" in sw or "onsite" in sw or "in-office" in sw:
            return "onsite"

    head = f"{title} {location or ''}".lower()
    body = (content or "").lower()
    if any(t in head for t in ("hybrid",)):
        return "hybrid"
    if any(t in head for t in ("remote", "work from home", "wfh")):
        return "remote"
    if any(t in head for t in ("on-site", "onsite", "in-office", "work from office", "wfo")):
        return "onsite"
    if re.search(r"\bhybrid\b|\bdays?\s+(?:in|from)\s+office\b", body):
        return "hybrid"
    if re.search(r"\b(?:100%|fully)?\s*remote\b|\bwork\s+from\s+home\b|\bwfh\b", body):
        return "remote"
    if re.search(r"\bon-?site\b|\bwork\s+from\s+office\b|\bin[- ]office\b|\bwfo\b", body):
        return "onsite"
    return None


def infer_employment_type(
    title: str,
    content: str = "",
    structured_type: str | None = None,
) -> str:
    t = (title or "").lower()
    st = (structured_type or "").lower()
    if any(k in t for k in ("intern", "internship", "summer trainee", "winter trainee", "industrial trainee", "apprentice")):
        return "internship"
    if "intern" in st:
        return "internship"
    if any(k in t for k in ("graduate", "fresher", "new grad", "entry level", "entry-level", "trainee", "get ", "graduate engineer")):
        return "graduate"
    if any(k in t for k in ("contract", "freelance", "consultant")):
        return "contract"
    if "contract" in st or "temporary" in st:
        return "contract"
    body = (content or "").lower()[:2000]
    if re.search(r"\b(?:this\s+internship|as\s+an\s+intern|internship\s+duration|internship\s+stipend)\b", body):
        return "internship"
    if re.search(r"\b(?:freshers?\s+can\s+apply|new\s+grad|graduate\s+engineer\s+trainee|entry[- ]level\s+role)\b", body):
        return "graduate"
    return "full_time"


def extract_skills(content: str, title: str = "") -> list[str]:
    text = f"{title}\n{content or ''}".lower()
    found: list[str] = []
    for display_name, pattern in COMPILED_SKILL_PATTERNS:
        if pattern.search(text):
            found.append(display_name)
            if len(found) >= 25:
                break
    return found


def infer_domain(title: str, content: str = "", skills: list[str] | None = None) -> str:
    t = (title or "").lower()
    body = f"{t} {(content or '')[:2500]}".lower()
    sk = {s.lower() for s in (skills or [])}

    rules = [
        ("AI / ML", ("machine learning", "deep learning", "artificial intelligence", "ai/ml", "ai engineer", "ml engineer", "nlp", "llm", "genai", "generative ai", "computer vision", "data scientist", "data science")),
        ("Data Analytics", ("data analyst", "business analyst", "analytics", "power bi", "tableau", "bi analyst", "data engineer", "etl")),
        ("Android / Mobile", ("android", "kotlin", "flutter", "ios ", "swift", "react native", "mobile developer", "mobile engineer")),
        ("Cloud / DevOps", ("devops", "sre", "site reliability", "cloud engineer", "kubernetes", "terraform", "platform engineer", "infrastructure")),
        ("Cybersecurity", ("cybersecurity", "security engineer", "infosec", "appsec", "soc analyst", "penetration")),
        ("QA / Testing", ("qa ", "quality assurance", "sdet", "test engineer", "automation testing", "manual testing")),
        ("Embedded / Hardware", ("embedded", "firmware", "vlsi", "rtl", "asic", "hardware engineer", "iot")),
        ("Full Stack Development", ("full stack", "full-stack", "fullstack", "mern", "mean")),
        ("Frontend Development", ("frontend", "front-end", "front end", "react developer", "angular", "ui developer", "web designer")),
        ("Backend Development", ("backend", "back-end", "back end", "api developer", "microservices", "distributed systems", "fastapi", "django", "spring boot")),
        ("Product / Design", ("ui/ux", "product designer", "ux designer", "product manager", "product analyst")),
    ]
    for domain, keywords in rules:
        if any(k in t for k in keywords):
            return domain
    for domain, keywords in rules:
        if sum(1 for k in keywords if k in body) >= 2:
            return domain
    if {"pytorch", "tensorflow", "machine learning", "nlp / llm"} & sk:
        return "AI / ML"
    if {"power bi", "data analytics"} & sk and "react" not in sk:
        return "Data Analytics"
    if {"android", "kotlin", "flutter"} & sk:
        return "Android / Mobile"
    if {"docker", "kubernetes", "terraform"} & sk and "react" not in sk:
        return "Cloud / DevOps"
    return "Software Engineering"


def extract_eligibility(title: str, content: str = "", employment_type: str | None = None) -> dict[str, Any]:
    text = f"{title}\n{content or ''}"
    low = text.lower()
    elig: dict[str, Any] = {}

    # CGPA requirement
    cgpa_m = re.search(r"(?:cgpa|gpa)\s*(?:of|>=|>|above|at\s+least|minimum)?\s*[:\-]?\s*(\d(?:\.\d{1,2})?)", low)
    if cgpa_m:
        try:
            val = float(cgpa_m.group(1))
            if 4.0 <= val <= 10.0:
                elig["min_cgpa"] = val
        except ValueError:
            pass

    # Percentage requirement
    pct_m = re.search(r"(?:minimum|at\s+least|>=)\s*(\d{2})\s*%\s*(?:in|across|aggregate|marks)", low)
    if pct_m:
        elig["min_percentage"] = int(pct_m.group(1))

    # Graduation / Batch years (e.g., 2025, 2026, 2027, 2028)
    years: list[int] = []
    for m in re.finditer(r"\b(202[4-9])\b", low):
        start, end = m.span()
        ctx = low[max(0, start - 45):min(len(low), end + 45)]
        if re.search(r"\b(?:batch|graduat(?:ing|ion)|class\s+of|passout|pass-out|students?\s+(?:of|in)|pursuing|passing\s+out)\b", ctx):
            yr = int(m.group(1))
            if yr not in years:
                years.append(yr)
    if years:
        years.sort()
        elig["graduation_years"] = years
        elig["graduation_year_min"] = years[0]
        elig["graduation_year_max"] = years[-1]

    # Degrees
    degree_patterns = [
        ("B.Tech", r"\bb\.?\s*tech\b"),
        ("B.E.", r"\bb\.?\s*e\.?\b"),
        ("M.Tech", r"\bm\.?\s*tech\b"),
        ("MCA", r"\bmca\b"),
        ("BCA", r"\bbca\b"),
        ("B.Sc", r"\bb\.?\s*sc\b"),
        ("M.Sc", r"\bm\.?\s*sc\b"),
    ]
    degrees = [label for label, pat in degree_patterns if re.search(pat, low)]
    if degrees:
        elig["degrees"] = degrees

    # Experience years required
    exp_range = re.search(r"(\d{1,2})\s*(?:[-–—]|to)\s*(\d{1,2})\s*\+?\s*years?\s+(?:of\s+)?(?:relevant\s+|work\s+|industry\s+|software\s+)?experience", low)
    exp_min = re.search(r"(?:minimum|at\s+least|min\.?)\s*(\d{1,2})\s*\+?\s*years?\s+(?:of\s+)?experience|(\d{1,2})\+\s*years?\s+(?:of\s+)?(?:relevant\s+|work\s+|industry\s+|software\s+)?experience", low)
    if exp_range:
        elig["min_experience_years"] = int(exp_range.group(1))
        elig["max_experience_years"] = int(exp_range.group(2))
    elif exp_min:
        elig["min_experience_years"] = int(exp_min.group(1) or exp_min.group(2))
    elif employment_type in {"internship", "graduate"} or any(k in low for k in ("0-1 year", "0-2 years", "freshers", "no prior experience")):
        elig["min_experience_years"] = 0

    return elig


def infer_experience_level(title: str, content: str, employment_type: str, eligibility: dict[str, Any]) -> str:
    t = (title or "").lower()
    min_exp = eligibility.get("min_experience_years")
    max_exp = eligibility.get("max_experience_years")
    if employment_type == "internship" or "intern" in t:
        return "internship"
    if any(k in t for k in ("senior", "sr.", "staff", "principal", "lead", "architect", "manager", "director", "vp")) or (min_exp is not None and min_exp >= 4):
        return "senior (4+ years)"
    if min_exp is not None and min_exp >= 2:
        return f"{min_exp}-{max_exp or min_exp + 2} years"
    if employment_type == "graduate" or any(k in t for k in ("fresher", "graduate", "trainee", "new grad", "entry", "junior", "associate")):
        return "fresher / entry-level"
    if min_exp is not None:
        return f"{min_exp}-{max_exp} years" if max_exp is not None else f"{min_exp}+ years"
    return "0-2 years"


def extract_duration(text: str) -> str | None:
    m = re.search(r"(?:duration|tenure|period)\s*[:\-]?\s*(\d{1,2}(?:\s*[-–to]+\s*\d{1,2})?\s*(?:months?|weeks?))|(\d{1,2}(?:\s*[-–to]+\s*\d{1,2})?\s*(?:months?|weeks?))\s+internship", text or "", re.I)
    if m:
        return re.sub(r"\s+", " ", (m.group(1) or m.group(2))).strip()[:80]
    return None


_PPO_CONFIRMED_RE = re.compile(
    r"\b(?:pre[- ]placement\s+offer\s+guaranteed|ppo\s+guaranteed|guaranteed\s+pre[- ]placement\s+offer|guaranteed\s+full[- ]time\s+(?:conversion|offer))\b",
    re.I,
)
_PPO_INDICATED_RE = re.compile(
    r"\b(?:pre[- ]placement\s+offers?|ppo(?:\s+opportunity|\s+based\s+on\s+performance)?|potential\s+ppo|full[- ]time\s+conversion|convert\s+to\s+full[- ]time|return\s+offers?|fte\s+conversion|possibility\s+of\s+permanent)\b",
    re.I,
)


def ppo_status(content: str, title: str = "") -> str:
    """Detect confirmed or indicated PPO / full-time conversion signals using word boundaries."""
    text = f"{title or ''} {content or ''}"
    if _PPO_CONFIRMED_RE.search(text):
        return "confirmed"
    if _PPO_INDICATED_RE.search(text):
        return "indicated"
    return "unknown"


def parse_datetime_safe(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        # Epoch ms vs seconds
        ts = value / 1000.0 if value > 1e12 else float(value)
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except (OSError, ValueError):
            return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        cleaned = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%b %d, %Y", "%B %d, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(raw[:30], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# Live Web Page / JSON-LD / Career Hub Link Extraction
# ---------------------------------------------------------------------------

def _iter_json_ld_job_postings(soup: BeautifulSoup):
    for script in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        raw = script.string or script.get_text()
        if not raw or not raw.strip():
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue
        stack = [payload]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
            elif isinstance(node, dict):
                node_type = node.get("@type")
                if isinstance(node_type, list):
                    is_job = any(str(t).lower() == "jobposting" for t in node_type)
                else:
                    is_job = str(node_type or "").lower() == "jobposting"
                if is_job:
                    yield node
                if "@graph" in node and isinstance(node["@graph"], list):
                    stack.extend(node["@graph"])


def _location_from_json_ld(job_ld: dict) -> str | None:
    loc = job_ld.get("jobLocation")
    if not loc:
        return None
    if isinstance(loc, list):
        parts = [_location_from_json_ld({"jobLocation": item}) for item in loc]
        valid = [p for p in parts if p]
        return "; ".join(valid[:3]) if valid else None
    if isinstance(loc, dict):
        addr = loc.get("address")
        if isinstance(addr, dict):
            chunks = [addr.get("addressLocality"), addr.get("addressRegion"), addr.get("addressCountry")]
            if isinstance(addr.get("addressCountry"), dict):
                chunks[-1] = addr["addressCountry"].get("name")
            text = ", ".join(str(c).strip() for c in chunks if c)
            return text or None
        if isinstance(addr, str):
            return addr.strip()
        if loc.get("name"):
            return str(loc["name"]).strip()
    return str(loc).strip() if isinstance(loc, str) else None


def extract_job_links_from_hub(base_url: str, html: str, company_hint: dict | None = None, limit: int = 8) -> list[str]:
    """When a discovered page is a careers listing hub, find individual job URLs on the same company/ATS."""
    soup = BeautifulSoup(html, "html.parser")
    base_host = (urlparse(base_url).hostname or "").lower().removeprefix("www.")
    allowed_domains = [base_host]
    if company_hint:
        allowed_domains.extend([company_hint.get("domain", ""), *(company_hint.get("extra_domains") or [])])

    job_url_tokens = ("/job/", "/jobs/", "/posting/", "/position/", "/opening/", "/career/", "/careers/", "/requisition/", "gh_jid=", "jobid=", "lever.co/", "greenhouse.io/", "ashbyhq.com/", "smartrecruiters.com/", "myworkdayjobs.com/")
    early_tokens = ("intern", "graduate", "fresher", "trainee", "software", "engineer", "developer", "analyst", "data", "ai", "ml", "backend", "frontend", "android")
    reject_tokens = ("/blog", "/news", "/login", "/signin", "/privacy", "/terms", "/cookie", "/faq", "mailto:", "javascript:", "#")

    scored_links: list[tuple[int, str]] = []
    seen: set[str] = {base_url}
    for a in soup.find_all("a", href=True):
        href = urljoin(base_url, a["href"].strip())
        if not href.startswith(("http://", "https://")) or href in seen:
            continue
        low_href = href.lower()
        if any(r in low_href for r in reject_tokens):
            continue
        link_host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if is_aggregator_host(link_host) or is_noise_host(link_host):
            continue
        same_org = any(d and host_matches(link_host, d) for d in allowed_domains) or is_public_ats_host(link_host)
        if not same_org:
            continue
        anchor_text = a.get_text(" ", strip=True).lower()
        if not (any(tok in low_href for tok in job_url_tokens) or any(tok in anchor_text for tok in early_tokens)):
            continue
        score = 0
        if any(tok in anchor_text for tok in ("intern", "graduate", "fresher", "trainee")):
            score += 4
        if any(tok in anchor_text for tok in early_tokens):
            score += 2
        if any(tok in low_href for tok in ("/job/", "gh_jid=", "jobid=", "lever.co/", "greenhouse.io/", "ashbyhq.com/", "myworkdayjobs.com/")):
            score += 3
        if "india" in anchor_text or "india" in low_href or any(c in anchor_text for c in ("pune", "bengaluru", "bangalore", "hyderabad", "mumbai", "noida", "remote")):
            score += 2
        if score >= 3:
            seen.add(href)
            scored_links.append((score, href))

    scored_links.sort(key=lambda x: x[0], reverse=True)
    return [u for _, u in scored_links[:limit]]


def _is_hub_listing_page(url: str, title: str, text: str, ld_count: int) -> bool:
    if ld_count == 1:
        return False
    low_t = (title or "").lower()
    low_u = (url or "").lower().rstrip("/")
    hub_title_cues = (
        "careers at ", "jobs at ", "current openings", "open positions",
        "search jobs", "browse jobs", "all jobs", "job openings",
        "internships in ", "jobs in india", "join our team",
    )
    if any(c in low_t for c in hub_title_cues) and len(text) < 4000:
        return True
    if low_u.endswith(("/careers", "/jobs", "/openings", "/join-us", "/careers/students", "/careers/internships")):
        return True
    return False


def _is_unsafe_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
        or not ip_obj.is_global
    )


def _validate_public_http_url(url: str) -> tuple[bool, str]:
    parsed = urlparse((url or "").strip())
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https") or not parsed.hostname:
        return False, "Only public http/https URLs are allowed"

    host = parsed.hostname.strip("[]").lower()
    if (
        not host
        or host in {"localhost", "localhost.localdomain"}
        or host.endswith((".localhost", ".local", ".internal"))
    ):
        return False, "Blocked local or internal hostname"

    try:
        port = parsed.port
    except ValueError:
        return False, "Invalid URL port"

    try:
        ip_obj = ipaddress.ip_address(host.split("%")[0])
    except ValueError:
        ip_obj = None
    if ip_obj is not None:
        if _is_unsafe_ip(ip_obj):
            return False, "Blocked non-public IP address"
        return True, ""

    try:
        addr_infos = socket.getaddrinfo(
            host,
            port or (443 if scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
    except OSError:
        return False, "Could not safely resolve host"

    if not addr_infos:
        return False, "Could not safely resolve host"

    for _, _, _, _, sockaddr in addr_infos:
        if not sockaddr:
            return False, "Could not safely resolve host"
        ip_str = str(sockaddr[0]).split("%")[0]
        try:
            resolved_ip = ipaddress.ip_address(ip_str)
        except ValueError:
            return False, "Could not safely resolve host"
        if _is_unsafe_ip(resolved_ip):
            return False, "Blocked non-public IP address"

    return True, ""


def fetch_page_enrichment(url: str, timeout: float = 12.0) -> dict[str, Any]:
    """Fetch a live job page and extract JSON-LD, clean text, metadata, and status signals."""
    max_redirects = 5
    current_url = (url or "").strip()
    visited: set[str] = set()
    resp = None

    for _ in range(max_redirects + 1):
        safe, reason = _validate_public_http_url(current_url)
        if not safe:
            return {"fetched": False, "error": reason}

        host = (urlparse(current_url).hostname or "").lower().removeprefix("www.")
        if any(host_matches(host, d) for d in SKIP_HTML_FETCH_DOMAINS):
            return {"fetched": False, "skipped": True}

        if current_url in visited:
            return {"fetched": False, "error": "Redirect loop detected"}
        visited.add(current_url)

        try:
            resp = httpx.get(
                current_url,
                follow_redirects=False,
                timeout=timeout,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                },
            )
        except Exception as exc:
            return {"fetched": False, "error": str(exc)[:200]}

        if resp.status_code in (301, 302, 303, 307, 308):
            headers = getattr(resp, "headers", None) or {}
            location = (headers.get("location") or "").strip()
            if location:
                current_url = urljoin(current_url, location)
                continue
        break
    else:
        return {"fetched": False, "error": "Too many redirects"}

    if resp is None:
        return {"fetched": False, "error": "No response received"}

    final_url = str(getattr(resp, "url", None) or current_url)
    if resp.status_code >= 400:
        return {"fetched": True, "http_status": resp.status_code, "closed": resp.status_code in (404, 410), "final_url": final_url}

    content_type = (resp.headers.get("content-type") or "").lower()
    if "html" not in content_type and "xml" not in content_type and "json" not in content_type:
        return {"fetched": False, "http_status": resp.status_code}

    html = resp.text[:400_000]
    soup = BeautifulSoup(html, "html.parser")
    ld_postings = list(_iter_json_ld_job_postings(soup))
    ld = ld_postings[0] if ld_postings else None

    # Extract clean main text (drop scripts, styles, nav, footer)
    soup_clean = BeautifulSoup(html, "html.parser")
    for tag in soup_clean(["script", "style", "noscript", "svg"]):
        tag.decompose()
    main_el = soup_clean.find("main") or soup_clean.find("article") or soup_clean.body or soup_clean
    body_text = re.sub(r"\s+", " ", main_el.get_text(" ", strip=True))
    low_body = body_text.lower()

    if any(marker in low_body for marker in CLOSED_MARKERS):
        return {"fetched": True, "http_status": resp.status_code, "closed": True, "final_url": final_url}

    h1 = soup.find("h1")
    h1_text = h1.get_text(" ", strip=True) if h1 else ""
    og_title = soup.find("meta", property="og:title")
    page_title = (soup.title.get_text(" ", strip=True) if soup.title else "") or (og_title["content"] if og_title and og_title.get("content") else "")

    result: dict[str, Any] = {
        "fetched": True,
        "http_status": resp.status_code,
        "closed": False,
        "final_url": final_url,
        "raw_html": html,
        "page_title": h1_text or page_title,
        "body_text": body_text[:12000],
        "is_hub": _is_hub_listing_page(final_url, page_title or h1_text, body_text, len(ld_postings)),
    }

    if ld:
        ld_desc = BeautifulSoup(str(ld.get("description") or ""), "html.parser").get_text(" ", strip=True)
        org = ld.get("hiringOrganization")
        org_name = org.get("name") if isinstance(org, dict) else (str(org) if org else None)
        emp_type = ld.get("employmentType")
        if isinstance(emp_type, list):
            emp_type = ", ".join(map(str, emp_type))
        result.update({
            "ld_title": str(ld.get("title") or "").strip() or None,
            "ld_description": ld_desc[:12000] if ld_desc else None,
            "ld_org_name": org_name,
            "ld_location": _location_from_json_ld(ld),
            "ld_workplace": str(ld.get("jobLocationType") or "").strip() or None,
            "ld_employment_type": str(emp_type or "").strip() or None,
            "ld_salary": ld.get("baseSalary") if isinstance(ld.get("baseSalary"), dict) else None,
            "ld_date_posted": parse_datetime_safe(ld.get("datePosted")),
            "ld_valid_through": parse_datetime_safe(ld.get("validThrough")),
        })

    return result


# ---------------------------------------------------------------------------
# Optional LLM Field Rescue (only when key is configured & key fields missing)
# ---------------------------------------------------------------------------

def llm_rescue_missing_fields(title: str, description: str, current_fields: dict[str, Any]) -> dict[str, Any]:
    """Use OpenAI only when compensation digits or key structured fields couldn't be parsed deterministically."""
    if not settings.openai_api_key or not description or len(description) < 80:
        return {}
    low = description.lower()
    has_pay_digits = bool(
        re.search(r"(?:stipend|ctc|lpa|salary|compensation|remuneration|package|₹|inr|rs\.?|\$)[^\n]{0,45}\d|\d[^\n]{0,35}(?:stipend|ctc|lpa|per\s+month|per\s+annum|/\s*mo)", low)
    )
    need_comp = current_fields.get("stipend_status") == "undisclosed" and current_fields.get("ctc_min") is None and has_pay_digits
    need_skills = not current_fields.get("required_skills")
    need_loc = current_fields.get("location") in (None, "", "Not specified")
    if not (need_comp or need_skills or need_loc):
        return {}

    try:
        from openai import OpenAI
        client = OpenAI(api_key=settings.openai_api_key, timeout=15.0)
        resp = client.chat.completions.create(
            model=settings.openai_model,
            response_format={"type": "json_object"},
            temperature=0.0,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Extract structured job posting fields strictly from the provided text. "
                        "Never invent amounts or locations not explicitly present. Return JSON with keys: "
                        "is_active_job_posting (bool), clean_title (str|null), company_name (str|null), "
                        "location (str|null), work_mode ('remote'|'hybrid'|'onsite'|null), "
                        "stipend_min_monthly (int|null), stipend_max_monthly (int|null), "
                        "ctc_min_annual (int|null), ctc_max_annual (int|null), currency (str|null), "
                        "skills (list[str]), min_experience_years (int|null), min_cgpa (float|null), "
                        "graduation_years (list[int]). Convert LPA to annual integer (e.g. 8 LPA -> 800000)."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps({"title": title, "description": description[:5500]}),
                },
            ],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Relevance & Anti-Noise Validation Classifier
# ---------------------------------------------------------------------------

_SENIOR_TITLE_RE = re.compile(
    r"\b(?:senior|sr\.?|staff|principal|distinguished|fellow|lead|tech\s+lead|team\s+lead|"
    r"architect|manager|director|vp|vice\s+president|head\s+of|mts|smts|lmts|"
    r"member\s+of\s+technical\s+staff|sde\s*[-–]?\s*(?:ii|iii|iv|2|3|4)|"
    r"swe\s*[-–]?\s*(?:ii|iii|iv|2|3|4)|(?:software\s+)?engineer\s*[-–]?\s*(?:ii|iii|iv|2|3|4)|"
    r"l[4-7]|e[4-6]|ic[3-6])\b",
    re.I,
)
_SPAM_ROLE_RE = re.compile(
    r"\b(?:telecaller|telesales|field\s+sales|inside\s+sales|door\s+to\s+door|delivery\s+executive|"
    r"delivery\s+partner|campus\s+ambassador|bpo\s+voice|customer\s+care\s+executive|"
    r"customer\s+support|technical\s+support|helpdesk|service\s+desk|cold\s+calling|"
    r"insurance\s+agent|payroll|recruitment\s+coordinator|talent\s+acquisition|hr\s+intern|"
    r"human\s+resources|pharmacy|pharmacist|nursing|chartered\s+accountant|accountant|"
    r"legal\s+intern|tax\s+intern|talent\s+community|talent\s+network|general\s+application|"
    r"future\s+opportunities|expression\s+of\s+interest|submit\s+your\s+resume|"
    r"business\s+development\s+(?:associate|intern|executive)|mechanical\s+engineer|"
    r"electrical\s+engineer|civil\s+engineer|chemical\s+engineer|data\s+entry|"
    r"content\s+writer|digital\s+marketing|social\s+media|seo\s+(?:intern|specialist)|"
    r"video\s+editor|graphic\s+design\w*|operations\s+executive)\b",
    re.I,
)
_NON_JOB_URL_RE = re.compile(
    r"(?:/blog/|/blogs/|/news/|/press/|/article/|/articles/|/articleshow/|/interview[-_]|/salary/|/salaries/|"
    r"/reviews/|/courses?/|/tutorial|/wiki/|/questions/|/tag/|/category/|/jobs/search|/job-search|"
    r"/search-results|/internships/?$|/location/|/life-at-|/our-culture|/job-alerts|"
    r"how-to-|top-\d+-|what-is-|/jobs/role/|mass-hiring|fresher-jobs|off-campus-drive|"
    r"/job-descriptions/|/student-entry-level-programs|/careers/internships\.html|/careers/job-openings|"
    r"/careers/students/?$|/careers/university/?$|/careers/freshers/?$|/early-careers/?$|/join-deloitte/students)",
    re.I,
)
_NON_JOB_TITLE_RE = re.compile(
    r"(?:^(?:top\s+\d+|how\s+to\s+|best\s+internships|jobs\s+in\s+|internships\s+in\s+|\d+[+,]?\s+(?:software|intern|developer)\s+jobs|"
    r"careers?\s+(?:at|home|overview)|about\s+careers|salary\s+for\s+|interview\s+questions|search\s+india\s+jobs|"
    r"mass\s+hiring|job\s+openings\s+at|entry\s+level\s+careers|student\s+and\s+entry-level\s+programs|"
    r"explore\s+internships|university\s+recruiting|early\s+careers\s+at|students\s*&\s*graduates|"
    r"join\s+our\s+talent\s+(?:community|network)|search\s+jobs|freshers\s+it\s+jobs|today\s+fresher\s+it)|"
    r"multiple\s+companies|\b\d+\s+open\b|jobs\s+for\s+freshers|apply\s+free|get\s+hired\s+faster|"
    r"job\s+description\s*:\s*salary|internships\s+at\s+deloitte|development\s+company\s+india|services\s+india)",
    re.I,
)
_ROLE_TITLE_RE = re.compile(
    r"\b(?:intern|internship|graduate|trainee|fresher|junior|entry[- ]?level|apprentice|"
    r"software|developer|engineer|sde|swe|programmer|data\s+scien\w*|data\s+analy\w*|"
    r"data\s+engineer\w*|machine\s+learning|ai|ml|backend|frontend|full\s*stack|"
    r"devops|sre|android|ios|flutter|qa|sdet|tester|analyst|scientist|associate|designer)\b",
    re.I,
)


def evaluate_job_relevance(
    title: str,
    description: str,
    url: str,
    location: str,
    domain: str,
    employment_type: str,
    eligibility: dict[str, Any],
    source_tier: str,
    published_at: datetime | None = None,
    deadline_at: datetime | None = None,
    profile_domains: list[str] | None = None,
    profile_skills: list[str] | None = None,
    profile_grad_year: int | None = None,
    query: str | None = None,
    company_name: str | None = None,
) -> tuple[bool, float, str]:
    """Return (is_valid, relevance_score_0_to_100, rejection_reason_if_invalid)."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if is_noise_host(host) or _NON_JOB_URL_RE.search(url):
        return False, 0.0, "Non-job informational or search directory URL"
    if _NON_JOB_TITLE_RE.search(title.strip()):
        return False, 0.0, "Generic directory/article title rather than a specific role"
    if company_name == "Hiring Employer (via Job Board)":
        return False, 0.0, "Missing identifiable hiring employer on third-party board"

    text = f"{title} {description or ''}".lower()
    if any(marker in text for marker in CLOSED_MARKERS):
        return False, 0.0, "Job posting explicitly states it is closed or expired"

    title_low = title.lower()
    if not _ROLE_TITLE_RE.search(title_low):
        return False, 0.0, "Missing technical/early-career role signal in title"

    if source_tier == "third_party" and len(title.strip()) + len((description or "").strip()) < 55:
        return False, 0.0, "Insufficient listing details on third-party source"

    if not india_relevant(location, description, title):
        return False, 0.0, "Not India-located or India-remote eligible"

    now = datetime.now(timezone.utc)
    if deadline_at and deadline_at < now:
        return False, 0.0, "Application deadline has already passed"
    if published_at and (now - published_at).days > 60:
        return False, 0.0, "Stale job posting older than 60 days"
    # Reject explicitly old year cohorts like "Summer 2023" or "2022 Batch"
    stale_years = [int(y) for y in re.findall(r"\b(201\d|202[0-4])\b", title)]
    if stale_years and max(stale_years) < now.year - 1:
        return False, 0.0, "Stale past-year cohort in title"

    query_low = (query or "").lower()
    wants_senior = any(w in query_low for w in ("senior", "sr", "staff", "lead", "manager", "principal", "experienced"))
    is_early_profile = profile_grad_year is not None or not wants_senior
    if is_early_profile and not wants_senior:
        if _SENIOR_TITLE_RE.search(title_low):
            return False, 0.0, "Senior/leadership role unsuitable for internship/early-career target"
        min_exp = eligibility.get("min_experience_years")
        if min_exp is not None and min_exp >= 3:
            return False, 0.0, f"Requires {min_exp}+ years of experience"

    if _SPAM_ROLE_RE.search(title_low) and not any(w in query_low for w in ("sales", "ambassador", "bpo", "calling")):
        return False, 0.0, "Non-technical high-noise role"

    # Compute relevance score (0-100)
    score = 32.0
    if source_tier == "official_company":
        score += 20.0
    elif source_tier == "company_ats":
        score += 18.0
    else:
        score += 3.0

    if re.search(r"\b(?:intern|internship|graduate|trainee|fresher|new\s+grad|entry[- ]?level)\b", title_low):
        score += 16.0
    elif employment_type in {"internship", "graduate"}:
        score += 14.0
    elif employment_type == "full_time" and (eligibility.get("min_experience_years") or 0) <= 1:
        score += 8.0

    if published_at:
        age_days = max(0, (now - published_at).days)
        if age_days <= 14:
            score += 10.0
        elif age_days <= 30:
            score += 5.0

    if query_low:
        q_tokens = [tok for tok in re.split(r"[^a-z0-9]+", query_low) if len(tok) >= 2]
        if q_tokens:
            hits = sum(1 for tok in q_tokens if tok in text)
            ratio = hits / len(q_tokens)
            if ratio == 0 and len(q_tokens) >= 1:
                return False, 0.0, "Does not match search query terms"
            score += 20.0 * ratio

    if profile_domains:
        dom_tokens = {d.lower() for d in profile_domains}
        if domain.lower() in dom_tokens or any(d in text for d in dom_tokens if d != "any computer science role"):
            score += 12.0

    if profile_skills:
        sk_hits = sum(1 for s in profile_skills if s.lower() in text)
        score += min(15.0, sk_hits * 3.5)

    if len(description or "") >= 300:
        score += 5.0

    return True, round(min(100.0, score), 1), ""


def extract_full_job_record(
    *,
    url: str,
    raw_title: str,
    raw_content: str = "",
    raw_location: str | None = None,
    company_hint: dict | None = None,
    structured_salary: dict | None = None,
    structured_workplace: str | None = None,
    structured_employment_type: str | None = None,
    structured_org: str | None = None,
    structured_published: Any = None,
    structured_deadline: Any = None,
    enrich_live: bool = True,
    allow_llm: bool = False,
) -> dict[str, Any]:
    """Assemble and normalize all job fields from ATS/search/live webpage."""
    page_info: dict[str, Any] = {}
    if enrich_live and not structured_salary and len(raw_content or "") < 2500:
        page_info = fetch_page_enrichment(url, timeout=8.0)

    final_url = page_info.get("final_url") or url
    if page_info.get("closed"):
        return {"closed": True, "url": final_url}
    if page_info.get("is_hub"):
        return {
            "is_hub": True,
            "url": final_url,
            "raw_html": page_info.get("raw_html") or "",
        }

    # Prefer structured JSON-LD / fetched body over short search snippets
    best_title = page_info.get("ld_title") or (page_info.get("page_title") if len(raw_title or "") < 12 else None) or raw_title
    ld_desc = page_info.get("ld_description") or ""
    body_text = page_info.get("body_text") or ""
    best_content = ld_desc if len(ld_desc) >= len(raw_content or "") else (body_text if len(body_text) > len(raw_content or "") + 80 else (raw_content or body_text))
    best_content = (best_content or "").strip()[:12000]

    best_org = structured_org or page_info.get("ld_org_name")
    best_loc_raw = page_info.get("ld_location") or raw_location
    best_salary = structured_salary or page_info.get("ld_salary")
    best_workplace = structured_workplace or page_info.get("ld_workplace")
    best_emp_raw = structured_employment_type or page_info.get("ld_employment_type")
    published_at = parse_datetime_safe(structured_published) or page_info.get("ld_date_posted")
    deadline_at = parse_datetime_safe(structured_deadline) or page_info.get("ld_valid_through")

    company_name, company_website, careers_url, matched_reg = resolve_company_identity(
        final_url, best_title, best_content, company_hint=company_hint, structured_org=best_org
    )
    title = clean_job_title(best_title, company_name=company_name)
    location, country = extract_location(best_loc_raw, title, best_content)
    emp_type = infer_employment_type(title, best_content, best_emp_raw)
    work_mode = infer_work_mode(location, title, best_content, best_workplace)
    skills = extract_skills(best_content, title)
    domain = infer_domain(title, best_content, skills)
    eligibility = extract_eligibility(title, best_content, emp_type)
    experience_level = infer_experience_level(title, best_content, emp_type, eligibility)
    duration = extract_duration(best_content)
    ppo = ppo_status(best_content, title)
    comp = extract_compensation(best_content, title, structured_salary=best_salary, employment_type=emp_type)
    source_tier = classify_source_tier(final_url, matched_reg, company_name=company_name)

    # Optional LLM rescue ONLY when explicitly enabled on final selected candidates
    rescued = (
        llm_rescue_missing_fields(
            title,
            best_content,
            {
                "stipend_status": comp["stipend_status"],
                "ctc_min": comp["ctc_min"],
                "required_skills": skills,
                "location": location,
            },
        )
        if allow_llm
        else {}
    )
    if rescued:
        if rescued.get("is_active_job_posting") is False:
            return {"closed": True, "url": final_url}
        if rescued.get("location") and location == "Not specified":
            location, country = extract_location(str(rescued["location"]), title, best_content)
        if not work_mode and rescued.get("work_mode") in {"remote", "hybrid", "onsite"}:
            work_mode = rescued["work_mode"]
        if not skills and isinstance(rescued.get("skills"), list):
            skills = [str(s).strip() for s in rescued["skills"] if str(s).strip()][:20]
        if comp["stipend_min"] is None and rescued.get("stipend_min_monthly"):
            try:
                smin = int(rescued["stipend_min_monthly"])
                smax = int(rescued.get("stipend_max_monthly") or smin)
                if smin > 0:
                    comp.update({
                        "stipend_status": "paid",
                        "stipend_min": min(smin, smax),
                        "stipend_max": max(smin, smax),
                        "stipend_period": "monthly",
                        "currency": rescued.get("currency") or comp.get("currency") or "INR",
                    })
            except (TypeError, ValueError):
                pass
        if comp["ctc_min"] is None and rescued.get("ctc_min_annual"):
            try:
                cmin = int(rescued["ctc_min_annual"])
                cmax = int(rescued.get("ctc_max_annual") or cmin)
                if cmin > 0:
                    comp.update({
                        "stipend_status": "paid",
                        "ctc_min": min(cmin, cmax),
                        "ctc_max": max(cmin, cmax),
                        "ctc_currency": rescued.get("currency") or "INR",
                        "compensation_type": "both" if comp.get("stipend_min") else "ctc",
                    })
            except (TypeError, ValueError):
                pass
        if rescued.get("min_experience_years") is not None and "min_experience_years" not in eligibility:
            try:
                eligibility["min_experience_years"] = int(rescued["min_experience_years"])
            except (TypeError, ValueError):
                pass
        if rescued.get("min_cgpa") is not None and "min_cgpa" not in eligibility:
            try:
                eligibility["min_cgpa"] = float(rescued["min_cgpa"])
            except (TypeError, ValueError):
                pass
        if isinstance(rescued.get("graduation_years"), list) and "graduation_years" not in eligibility:
            yrs = [int(y) for y in rescued["graduation_years"] if str(y).isdigit()]
            if yrs:
                eligibility["graduation_years"] = sorted(yrs)
                eligibility["graduation_year_min"] = min(yrs)
                eligibility["graduation_year_max"] = max(yrs)

    verified_live = bool(page_info.get("fetched") and page_info.get("http_status") == 200 and not page_info.get("closed"))

    return {
        "closed": False,
        "is_hub": False,
        "url": final_url,
        "title": title,
        "description": best_content,
        "location": location,
        "country": country,
        "work_mode": work_mode,
        "domain": domain,
        "employment_type": emp_type,
        "experience_level": experience_level,
        "required_skills": skills,
        "eligibility": eligibility,
        "duration": duration,
        "ppo_status": ppo,
        "published_at": published_at,
        "deadline_at": deadline_at,
        "source_tier": source_tier,
        "verified_live": verified_live,
        "company_name": company_name,
        "company_website": company_website,
        "careers_url": careers_url,
        "matched_registry": matched_reg,
        **comp,
    }
