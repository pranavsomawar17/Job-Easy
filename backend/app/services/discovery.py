import re
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.data.company_registry import TARGET_COMPANIES, AGGREGATOR_DOMAINS, PUBLIC_ATS_DOMAINS
from app.models import CandidateProfile, Company, CompanySource, Job, JobSource, JobVerification, AgentRun

INDIA_TERMS = (
    "india", "bharat", "pune", "mumbai", "bengaluru", "bangalore", "hyderabad",
    "delhi", "gurugram", "gurgaon", "noida", "chennai", "kolkata", "ahmedabad",
    "jaipur", "kochi", "indore", "nagpur", "remote india", "maharashtra",
)
FOREIGN_TERMS = (
    "united states", "usa", "u.s.", "united kingdom", "uk", "canada", "australia",
    "germany", "france", "singapore", "ireland", "netherlands", "switzerland",
    "poland", "uae", "dubai", "new york", "california", "london", "toronto",
    "sydney", "berlin",
)
COUNTRY_ALIASES = {
    "india": {"india", "in", "ind", "bharat"},
    "united states": {"united states", "united states of america", "usa", "us"},
    "united kingdom": {"united kingdom", "uk", "gb", "gbr"},
    "canada": {"canada", "ca", "can"},
    "australia": {"australia", "au", "aus"},
}
JOB_TERMS = ("intern", "internship", "graduate", "trainee", "fresher", "junior", "entry level", "software engineer", "developer", "data analyst", "machine learning", "associate engineer")


def _normalise_country(value: str | None) -> str | None:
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


def _india_relevant(location: str | None, content: str, title: str = "") -> bool:
    loc = (location or "").strip().lower()
    text = f"{title} {content or ''}".lower()
    if loc in {"in", "ind", "india", "bharat"} or re.search(r"(?:^|[,\s])(?:in|ind)(?:$|[,\s])", loc):
        return True
    if any(term in loc for term in INDIA_TERMS):
        return True
    if any(term in loc for term in ("remote", "work from home", "anywhere")):
        return any(term in text for term in ("india", "indian residents", "based in india", "within india", "india remote"))
    if any(re.search(rf"\b{re.escape(term)}\b", loc) for term in FOREIGN_TERMS) and "india" not in loc:
        return False
    # A missing location must have explicit India eligibility evidence.
    return any(re.search(rf"\b{re.escape(term)}\b", text) for term in INDIA_TERMS)


def _stipend_details(content: str, title: str = "") -> dict:
    """Extract compensation conservatively; never turn an unqualified CTC into a stipend."""
    text = f"{title} {content or ''}"
    low = text.lower()
    unpaid = bool(re.search(
        r"\b(unpaid|without (?:any )?stipend|no stipend|not paid|without compensation|no monetary compensation)\b",
        low,
    ))
    explicit_undisclosed = bool(re.search(
        r"(?:stipend|salary|compensation)\s+(?:is\s+)?(?:not disclosed|not mentioned|not specified|confidential|will be discussed)", low
    ))

    # Only parse amounts near a stipend/pay/salary phrase or with an explicit currency.
    # LPA/CTC is annual compensation and is intentionally not treated as monthly stipend.
    number = r"(?:\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)"
    amount_re = re.compile(
        rf"(?:(?:₹|rs\.?\s*|inr\s*)(?P<a>{number})\s*(?P<ak>k|lakh| lakhs)?"
        rf"|(?P<b>{number})\s*(?P<bk>k|lakh|lakhs)?\s*(?:inr|rs\.?|rupees))",
        re.I,
    )
    context_re = re.compile(r"stipend|salary|remuneration|compensation|pay\s*(?:range|:|of|is)|per month|/\s*month|monthly", re.I)
    candidates = []
    for match in amount_re.finditer(text):
        start, end = match.span()
        context = text[max(0, start - 90):min(len(text), end + 90)]
        # Exclude unrelated numeric values (years, job IDs, experience) without nearby pay context.
        if not context_re.search(context):
            continue
        raw = match.group("a") or match.group("b")
        suffix = (match.group("ak") or match.group("bk") or "").strip().lower()
        value = float(raw.replace(",", ""))
        if suffix == "k":
            value *= 1000
        elif suffix.startswith("lakh"):
            value *= 100000
        candidates.append((int(value), start, end))

    # The second endpoint in a range often omits the currency marker: "₹10,000–20,000".
    if len(candidates) == 1:
        first_end = candidates[0][2]
        tail = text[first_end:first_end + 35]
        range_match = re.match(rf"\s*(?:[-–—]|to)\s*(?:₹|rs\.?\s*|inr\s*)?(?P<v>{number})\s*(?P<k>k)?", tail, re.I)
        if range_match:
            upper = float(range_match.group("v").replace(",", "")) * (1000 if range_match.group("k") else 1)
            candidates.append((int(upper), first_end + range_match.start(), first_end + range_match.end()))

    # Amounts commonly written without currency: "stipend: 15,000 per month".
    if not candidates:
        bare = re.search(
            rf"(?:stipend|salary|remuneration|compensation)[^\d₹]{{0,35}}(?P<a>{number})\s*(?P<k>k)?"
            rf"(?:\s*(?:[-–—]|to)\s*(?P<b>{number})\s*(?P<bk>k)?)?"
            rf"|(?P<c>{number})\s*(?P<ck>k)?[^\n]{{0,45}}(?:stipend|salary|remuneration|compensation)",
            text, re.I,
        )
        if bare:
            first = bare.group("a") or bare.group("c")
            first_k = bare.group("k") or bare.group("ck")
            value = float(first.replace(",", "")) * (1000 if first_k else 1)
            candidates.append((int(value), bare.start(), bare.end()))
            if bare.group("b"):
                second = float(bare.group("b").replace(",", "")) * (1000 if bare.group("bk") else 1)
                candidates.append((int(second), bare.start(), bare.end()))

    # Find a range only when the text explicitly joins two amounts with "-" or "to".
    minimum = maximum = None
    if candidates:
        minimum = candidates[0][0]
        maximum = candidates[1][0] if len(candidates) > 1 and (candidates[0][1] == candidates[1][1] or candidates[1][1] == candidates[0][2] or re.search(r"(?:[-–—]|\bto\b)", text[candidates[0][2]:candidates[1][1]])) else minimum

    currency = None
    if re.search(r"₹|\binr\b|\brs\.?\s*\d", low):
        currency = "INR"
    elif re.search(r"\$|\busd\b", low):
        currency = "USD"
    elif re.search(r"€|\beur\b", low):
        currency = "EUR"

    period = None
    if re.search(r"per\s*month|/\s*month|monthly|a month", low):
        period = "monthly"
    elif re.search(r"per\s*year|/\s*year|per annum|annually|annual salary", low):
        period = "yearly"
    elif re.search(r"one[- ]time|total stipend|for the entire internship", low):
        period = "one_time"
    elif re.search(r"per\s*week|weekly", low):
        period = "weekly"

    explicit_paid = bool(candidates) or bool(re.search(r"\bpaid internship\b|\bpaid role\b|\bpaid position\b|stipend (?:provided|offered|of|:)|stipend will be provided", low))
    if unpaid and explicit_paid:
        status = "unclear"
    elif unpaid:
        status = "unpaid"
    elif candidates or explicit_paid:
        status = "paid"
    elif explicit_undisclosed:
        status = "undisclosed"
    else:
        status = "undisclosed"

    evidence = None
    if candidates:
        _, start, end = candidates[0]
        evidence = text[max(0, start - 100):min(len(text), end + 100)].strip()
    else:
        for term in ("unpaid", "stipend", "salary", "compensation", "remuneration"):
            idx = low.find(term)
            if idx >= 0:
                evidence = text[max(0, idx - 80):min(len(text), idx + 180)].strip()
                break
    return {
        "stipend_status": status,
        "stipend_min": minimum,
        "stipend_max": maximum,
        "currency": currency or ("INR" if candidates else None),
        "stipend_period": period,
        "stipend_evidence": evidence,
    }


def _domain_name(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "company").lower().removeprefix("www.")
    path_parts = [part for part in parsed.path.split("/") if part]
    if host.endswith("greenhouse.io") and path_parts:
        return path_parts[0].replace("-", " ").title()
    if host == "jobs.lever.co" and path_parts:
        return path_parts[0].replace("-", " ").title()
    parts = host.split(".")
    return (parts[-2] if len(parts) > 1 else parts[0]).replace("-", " ").title()


def _search_tavily(query: str, max_results: int, include_domains: list[str] | None = None) -> list[dict]:
    if not settings.tavily_api_key:
        return []
    payload = {
        "api_key": settings.tavily_api_key,
        "query": query,
        "search_depth": "advanced",
        "max_results": max_results,
        "include_answer": False,
    }
    if include_domains:
        payload["include_domains"] = include_domains
    response = httpx.post("https://api.tavily.com/search", json=payload, timeout=40)
    response.raise_for_status()
    return response.json().get("results", [])


def _infer_type(title: str, content: str) -> str:
    text = f"{title} {content}".lower()
    if "intern" in text:
        return "internship"
    if any(x in text for x in ("graduate", "fresher", "entry level", "trainee", "new grad")):
        return "graduate"
    return "full_time"


def _extract_skills(content: str) -> list[str]:
    vocabulary = ["Python", "Java", "C++", "C", "JavaScript", "TypeScript", "SQL", "PostgreSQL", "React", "Node.js", "FastAPI", "Django", "Flask", "Spring Boot", "Android", "Kotlin", "TensorFlow", "PyTorch", "Machine Learning", "Power BI", "Excel", "AWS", "Docker", "Git", "REST API"]
    text = content.lower()
    return [skill for skill in vocabulary if re.search(r"\b" + re.escape(skill.lower()) + r"\b", text)][:20]


def _ppo_status(content: str) -> str:
    text = content.lower()
    if any(x in text for x in ("pre-placement offer guaranteed", "ppo guaranteed", "guaranteed pre placement offer")):
        return "confirmed"
    if any(x in text for x in ("pre-placement offer", "pre placement offer", "ppo opportunity", "ppo based on performance", "potential ppo")):
        return "indicated"
    return "unknown"


def _is_relevant(title: str, content: str) -> bool:
    text = f"{title} {content}".lower()
    return any(term in text for term in JOB_TERMS)


def _company_from_registry(url: str):
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    for entry in TARGET_COMPANIES:
        domain = entry["domain"].lower()
        if host == domain or host.endswith("." + domain):
            return entry
    return None


def _matches_company_hint(item: dict, company_hint: dict) -> bool:
    text = f"{item.get('title', '')} {item.get('content', '')}".lower()
    names = [company_hint["name"], *company_hint.get("aliases", [])]
    return any(name.lower() in text for name in names)


def _save_result(db: Session, item: dict, company_hint: dict | None = None, source_name: str | None = None) -> tuple[bool, bool]:
    url = item.get("url", "")
    if not url.startswith(("http://", "https://")):
        return False, False
    title = (item.get("title") or "Opportunity").strip()[:255]
    content = (item.get("content") or "")[:12000]
    location = item.get("location") or "Not specified"
    if not _is_relevant(title, content) or not _india_relevant(location, content, title):
        return False, False

    registry_company = _company_from_registry(url)
    if registry_company is None:
        registry_company = next((entry for entry in TARGET_COMPANIES if _matches_company_hint(item, entry)), None)
    company_hint = company_hint or registry_company
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    if company_hint:
        employer_domain = company_hint["domain"].lower()
        on_employer_domain = host == employer_domain or host.endswith("." + employer_domain)
        on_public_ats = any(host == ats or host.endswith("." + ats) for ats in PUBLIC_ATS_DOMAINS)
        on_aggregator = any(host == aggregator or host.endswith("." + aggregator) for aggregator in AGGREGATOR_DOMAINS)
        if not on_employer_domain and not (on_public_ats or (on_aggregator and source_name == "Job aggregator")):
            return False, False
        if not on_employer_domain and not _matches_company_hint(item, company_hint):
            return False, False
        company_name = company_hint["name"]
        company_website = f"https://{company_hint['domain']}"
    else:
        company_name = _domain_name(url)
        company_website = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    company = db.scalar(select(Company).where(Company.name.ilike(company_name)))
    company_created = False
    if not company:
        company = Company(name=company_name, website=company_website, careers_url=(company_hint or {}).get("careers_url") or url, is_watched=False)
        db.add(company)
        db.flush()
        company_created = True
    elif company_hint:
        company.website = company.website or company_website
        company.careers_url = company_hint["careers_url"]
    elif not company.careers_url:
        company.careers_url = url

    if not db.scalar(select(CompanySource).where(CompanySource.company_id == company.id, CompanySource.url == url)):
        db.add(CompanySource(company_id=company.id, source_type="official_careers" if source_name == "Official company careers" else "discovered_job_page", url=url))

    normalized = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()[:255]
    job = db.scalar(select(Job).where(Job.company_id == company.id, Job.normalized_title == normalized))
    stipend = _stipend_details(content, title)
    job_created = False
    if not job:
        job = Job(
            company_id=company.id, title=title, normalized_title=normalized,
            description=content, domain="Software / Technology", location=location,
            country="India", employment_type=_infer_type(title, content),
            hiring_status="uncertain", ppo_status=_ppo_status(content),
            required_skills=_extract_skills(content), **stipend,
        )
        db.add(job)
        db.flush()
        job_created = True
    else:
        if job.location in (None, "Not specified") and location != "Not specified":
            job.location = location
        if not job.description or len(content) > len(job.description):
            job.description = content
        # Enrich existing records with extracted compensation; never erase known values.
        for key, value in stipend.items():
            if value is not None and (key not in ("stipend_status",) or value != "undisclosed"):
                setattr(job, key, value)

    if not db.scalar(select(JobSource).where(JobSource.job_id == job.id, JobSource.source_url == url)):
        db.add(JobSource(job_id=job.id, source_name=source_name or "Web search", source_url=url, evidence_excerpt=content[:1500]))
    # Official company application links take precedence over aggregator links.
    if source_name == "Official company careers" or not job.application_url:
        job.application_url = url
    return company_created, job_created


def _search_queries(profile, query: str | None, locations: list[str] | None) -> list[str]:
    domains = profile.preferred_domains if profile else ["Software Engineering", "Backend Development", "AI/ML", "Data Analytics"]
    locs = locations or (profile.preferred_locations if profile else ["India", "Remote India"])
    if query:
        return [f"{query} India internship graduate fresher entry level official careers"]
    return [f'"{domain}" internship OR graduate OR fresher OR "entry level" {loc} India' for domain in domains[:5] for loc in locs[:2]]


def run_discovery(db: Session, query: str | None, locations: list[str] | None, max_results: int) -> dict:
    run = AgentRun(agent_name="company_first_discovery", status="running", items_found=0)
    db.add(run)
    db.flush()
    profile = db.scalar(select(CandidateProfile).order_by(CandidateProfile.id))
    if not settings.tavily_api_key:
        run.status = "needs_configuration"
        run.error_message = "Set TAVILY_API_KEY in the backend .env file to enable live web discovery."
        db.commit()
        return {"run_id": run.id, "status": run.status, "companies_found": 0, "jobs_found": 0, "message": run.error_message}

    companies_found = jobs_found = official_jobs = aggregator_jobs = 0
    search_errors: list[str] = []
    discovered_company_ids: set[int] = set()
    try:
        # Phase 1: company-owned career domains are always searched first.
        for employer in TARGET_COMPANIES:
            ats_sites = " OR ".join(f"site:{domain}" for domain in PUBLIC_ATS_DOMAINS)
            q = f'("{employer["name"]}" OR "{(employer.get("aliases") or [employer["name"]])[0]}") (site:{employer["domain"]} OR {ats_sites}) (intern OR internship OR graduate OR fresher OR "entry level" OR "software engineer") India'
            try:
                results = _search_tavily(q, max(2, min(max_results, 5)), [employer["domain"], *PUBLIC_ATS_DOMAINS])
            except Exception as exc:
                search_errors.append(f'{employer["name"]}: {str(exc)[:120]}')
                continue
            for item in results:
                c, j = _save_result(db, item, company_hint=employer, source_name="Official company careers")
                companies_found += int(c)
                jobs_found += int(j)
                official_jobs += int(j)
                if j:
                    company = db.scalar(select(Company).where(Company.name.ilike(employer["name"])))
                    if company:
                        discovered_company_ids.add(company.id)

        # Phase 2: ATS/company career pages found by broader queries.
        for search_query in _search_queries(profile, query, locations):
            try:
                results = _search_tavily(search_query, max(3, min(max_results, 10)))
            except Exception as exc:
                search_errors.append(f'General search: {str(exc)[:120]}')
                continue
            for item in results:
                url = item.get("url", "")
                host = (urlparse(url).hostname or "").lower().removeprefix("www.")
                if any(host == domain or host.endswith("." + domain) for domain in AGGREGATOR_DOMAINS):
                    # Aggregators are retained only as a fallback after official-domain checks.
                    c, j = _save_result(db, item, source_name="Job aggregator")
                    aggregator_jobs += int(j)
                else:
                    c, j = _save_result(db, item, source_name="Company / ATS career page")
                    official_jobs += int(j)
                companies_found += int(c)
                jobs_found += int(j)
                if url:
                    name = _domain_name(url)
                    company = db.scalar(select(Company).where(Company.name.ilike(name)))
                    if company:
                        discovered_company_ids.add(company.id)

        # Phase 3: query public ATS APIs from discovered official career links.
        for company_id in discovered_company_ids:
            company = db.get(Company, company_id)
            if company:
                jobs_found += extract_ats_jobs(db, company)

        run.status = "completed"
        run.items_found = jobs_found
        run.error_message = "; ".join(search_errors[:8]) if search_errors else None
        run.metadata_json = {"official_jobs": official_jobs, "aggregator_jobs": aggregator_jobs, "companies_checked": len(TARGET_COMPANIES), "search_errors": len(search_errors)}
        db.commit()
        warning = f" {len(search_errors)} search requests could not be completed; retry discovery to check those sources." if search_errors else ""
        return {
            "run_id": run.id, "status": run.status, "companies_found": companies_found,
            "jobs_found": jobs_found,
            "message": f"Company-first discovery completed. Checked {len(TARGET_COMPANIES)} official career domains before broader search; {official_jobs} official/company-page and {aggregator_jobs} aggregator results added. Review source links and verify vacancies.{warning}",
        }
    except Exception as exc:
        db.rollback()
        failed = AgentRun(agent_name="company_first_discovery", status="failed", items_found=0, error_message=str(exc)[:1000])
        db.add(failed)
        db.commit()
        return {"run_id": failed.id, "status": "failed", "companies_found": 0, "jobs_found": 0, "message": str(exc)[:500]}


def extract_ats_jobs(db: Session, company: Company) -> int:
    """Read public Greenhouse/Lever feeds where the board slug is discoverable."""
    urls = [company.careers_url or ""] + [s.url for s in company.sources]
    count = 0
    for url in urls:
        match = re.search(r"(?:boards\.greenhouse\.io|job-boards\.greenhouse\.io)/([a-z0-9_-]+)", url, re.I)
        lever = re.search(r"jobs\.lever\.co/([a-z0-9_-]+)", url, re.I)
        try:
            postings = []
            if match:
                response = httpx.get(f"https://boards-api.greenhouse.io/v1/boards/{match.group(1)}/jobs?content=true", timeout=20)
                response.raise_for_status()
                data = response.json()
                postings = [{"title": x.get("title"), "url": x.get("absolute_url"), "content": BeautifulSoup(x.get("content", ""), "html.parser").get_text(" ", strip=True), "location": (x.get("location") or {}).get("name")} for x in data.get("jobs", [])]
            elif lever:
                response = httpx.get(f"https://api.lever.co/v0/postings/{lever.group(1)}?mode=json", timeout=20)
                response.raise_for_status()
                postings = [{"title": x.get("text"), "url": x.get("hostedUrl"), "content": x.get("descriptionPlain", ""), "location": (x.get("categories") or {}).get("location")} for x in response.json()]
            for posting in postings:
                title, content = posting.get("title") or "", posting.get("content") or ""
                location = posting.get("location") or "Not specified"
                if not _is_relevant(title, content) or not _india_relevant(location, content, title):
                    continue
                normalized = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()[:255]
                job = db.scalar(select(Job).where(Job.company_id == company.id, Job.normalized_title == normalized))
                stipend = _stipend_details(content, title)
                if not job:
                    job = Job(
                        company_id=company.id, title=title[:255], normalized_title=normalized,
                        description=content[:12000], location=location, country="India",
                        employment_type=_infer_type(title, content), hiring_status="active",
                        ppo_status=_ppo_status(content), application_url=posting.get("url"),
                        last_verified_at=datetime.now(timezone.utc), required_skills=_extract_skills(content), **stipend,
                    )
                    db.add(job)
                    db.flush()
                    count += 1
                else:
                    for key, value in stipend.items():
                        if value is not None and (key != "stipend_status" or value != "undisclosed"):
                            setattr(job, key, value)
                source_url = posting.get("url") or url
                if not db.scalar(select(JobSource).where(JobSource.job_id == job.id, JobSource.source_url == source_url)):
                    db.add(JobSource(job_id=job.id, source_name="Greenhouse" if match else "Lever", source_url=source_url, evidence_excerpt=content[:1500]))
                if posting.get("url"):
                    job.application_url = posting["url"]
        except Exception:
            continue
    return count


def verify_job(db: Session, job: Job) -> dict:
    """A 200 response alone is not proof. Require job-specific text or an explicit closed signal."""
    url = job.application_url
    if not url:
        return {"status": "uncertain", "evidence": "No application URL available."}
    try:
        response = httpx.get(url, follow_redirects=True, timeout=20, headers={"User-Agent": "HireHuntAI/0.5 (personal job research)"})
        text = BeautifulSoup(response.text, "html.parser").get_text(" ", strip=True).lower()
        title = job.title.lower()
        closed_markers = ("no longer accepting applications", "job is no longer available", "position has been filled", "this job has expired", "application deadline has passed")
        if any(marker in text for marker in closed_markers):
            status, evidence = "closed", "Page contains an explicit closed/expired vacancy message."
        elif response.status_code == 200 and title[:35] in text:
            status, evidence = "active", "The fetched page contains the specific vacancy title."
        else:
            status, evidence = "uncertain", f"HTTP {response.status_code}; page did not provide sufficient job-specific evidence."
        job.hiring_status = status
        job.last_verified_at = datetime.now(timezone.utc)
        db.add(JobVerification(job_id=job.id, status=status, http_status=response.status_code, evidence=evidence, checked_url=str(response.url)))
        return {"status": status, "evidence": evidence}
    except Exception as exc:
        evidence = f"Verification request failed: {str(exc)[:250]}"
        db.add(JobVerification(job_id=job.id, status="uncertain", evidence=evidence, checked_url=url))
        return {"status": "uncertain", "evidence": evidence}
