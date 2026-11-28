import re
from datetime import datetime, timezone
from urllib.parse import urlparse
import httpx
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import settings
from app.models import CandidateProfile, Company, CompanySource, Job, JobSource, JobVerification, AgentRun

JOB_TERMS = ("intern", "internship", "graduate", "trainee", "fresher", "junior", "entry level", "software engineer", "developer", "data analyst", "machine learning")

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

def _search_tavily(query: str, max_results: int) -> list[dict]:
    if not settings.tavily_api_key:
        return []
    response = httpx.post(
        "https://api.tavily.com/search",
        json={"api_key": settings.tavily_api_key, "query": query, "search_depth": "advanced", "max_results": max_results, "include_answer": False},
        timeout=35,
    )
    response.raise_for_status()
    return response.json().get("results", [])

def _infer_type(title: str, content: str) -> str:
    text = f"{title} {content}".lower()
    if "intern" in text: return "internship"
    if any(x in text for x in ("graduate", "fresher", "entry level", "trainee")): return "graduate"
    return "full_time"

def _extract_skills(content: str) -> list[str]:
    vocabulary = ["Python", "Java", "C++", "C", "JavaScript", "TypeScript", "SQL", "PostgreSQL", "React", "Node.js", "FastAPI", "Django", "Flask", "Spring Boot", "Android", "Kotlin", "TensorFlow", "PyTorch", "Machine Learning", "Power BI", "Excel", "AWS", "Docker", "Git", "REST API"]
    text = content.lower()
    return [skill for skill in vocabulary if re.search(r"\b" + re.escape(skill.lower()) + r"\b", text)][:20]

def _ppo_status(content: str) -> str:
    text = content.lower()
    confirmed_phrases = ("pre-placement offer guaranteed", "ppo guaranteed", "guaranteed pre placement offer")
    indicated_phrases = ("pre-placement offer", "pre placement offer", "ppo opportunity", "ppo based on performance", "potential ppo")
    if any(x in text for x in confirmed_phrases): return "confirmed"
    if any(x in text for x in indicated_phrases): return "indicated"
    return "unknown"

def _is_relevant(title: str, content: str) -> bool:
    text = f"{title} {content}".lower()
    return any(term in text for term in JOB_TERMS)

def _save_result(db: Session, item: dict) -> tuple[bool, bool]:
    url = item.get("url", "")
    if not url.startswith(("http://", "https://")):
        return False, False
    title = (item.get("title") or "Opportunity").strip()[:255]
    content = (item.get("content") or "")[:12000]
    if not _is_relevant(title, content):
        return False, False
    company_name = _domain_name(url)
    company = db.scalar(select(Company).where(Company.name.ilike(company_name)))
    company_created = False
    if not company:
        company = Company(name=company_name, website=f"{urlparse(url).scheme}://{urlparse(url).netloc}", careers_url=url, is_watched=False)
        db.add(company); db.flush(); company_created = True
    elif not company.careers_url:
        company.careers_url = url
    if not db.scalar(select(CompanySource).where(CompanySource.company_id == company.id, CompanySource.url == url)):
        db.add(CompanySource(company_id=company.id, source_type="discovered_career_or_job_page", url=url))
    normalized = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()[:255]
    job = db.scalar(select(Job).where(Job.company_id == company.id, Job.normalized_title == normalized))
    job_created = False
    if not job:
        job = Job(company_id=company.id, title=title, normalized_title=normalized, description=content,
                  domain="Software / Technology", location="Not specified", employment_type=_infer_type(title, content),
                  hiring_status="uncertain", ppo_status=_ppo_status(content), required_skills=_extract_skills(content))
        db.add(job); db.flush(); job_created = True
    if not db.scalar(select(JobSource).where(JobSource.job_id == job.id, JobSource.source_url == url)):
        db.add(JobSource(job_id=job.id, source_name="Tavily web discovery", source_url=url, evidence_excerpt=content[:1500]))
    job.application_url = job.application_url or url
    return company_created, job_created

def run_discovery(db: Session, query: str | None, locations: list[str] | None, max_results: int) -> dict:
    run = AgentRun(agent_name="internet_discovery", status="running", items_found=0)
    db.add(run); db.flush()
    profile = db.scalar(select(CandidateProfile).order_by(CandidateProfile.id))
    domains = (profile.preferred_domains if profile else ["Software Engineering", "Backend Development", "AI/ML", "Data Analytics"])
    locs = locations or (profile.preferred_locations if profile else ["India", "Remote worldwide"])
    searches = [query] if query else [f"{domain} internship OR fresher jobs {loc}" for domain in domains[:5] for loc in locs[:2]]
    if not settings.tavily_api_key:
        run.status = "needs_configuration"
        run.error_message = "Set TAVILY_API_KEY in the backend .env file to enable live web discovery."
        db.commit()
        return {"run_id": run.id, "status": run.status, "companies_found": 0, "jobs_found": 0, "message": run.error_message}
    companies = jobs = 0
    discovered_company_ids: set[int] = set()
    try:
        for search_query in searches:
            results = _search_tavily(search_query, max(3, min(max_results, 10)))
            for item in results:
                c, j = _save_result(db, item)
                companies += int(c); jobs += int(j)
                url = item.get("url", "")
                if url:
                    cname = _domain_name(url)
                    found_company = db.scalar(select(Company).where(Company.name.ilike(cname)))
                    if found_company: discovered_company_ids.add(found_company.id)
        for company_id in discovered_company_ids:
            company = db.get(Company, company_id)
            if company: jobs += extract_ats_jobs(db, company)
        run.status = "completed"; run.items_found = jobs
        run.error_message = None
        db.commit()
        return {"run_id": run.id, "status": run.status, "companies_found": companies, "jobs_found": jobs, "message": "Discovery completed. Review source links and verify uncertain listings."}
    except Exception as exc:
        db.rollback()
        failed = AgentRun(agent_name="internet_discovery", status="failed", items_found=0, error_message=str(exc)[:1000])
        db.add(failed); db.commit()
        return {"run_id": failed.id, "status": "failed", "companies_found": 0, "jobs_found": 0, "message": str(exc)[:500]}

def extract_ats_jobs(db: Session, company: Company) -> int:
    """Extract public Greenhouse/Lever board postings only when the board slug is known from the URL."""
    urls = [company.careers_url or ""] + [s.url for s in company.sources]
    count = 0
    for url in urls:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        match = re.search(r"(?:boards\.greenhouse\.io|job-boards\.greenhouse\.io)/([a-z0-9_-]+)", url, re.I)
        lever = re.search(r"jobs\.lever\.co/([a-z0-9_-]+)", url, re.I)
        try:
            postings = []
            if match:
                data = httpx.get(f"https://boards-api.greenhouse.io/v1/boards/{match.group(1)}/jobs?content=true", timeout=20).json()
                postings = [{"title": x.get("title"), "url": x.get("absolute_url"), "content": BeautifulSoup(x.get("content", ""), "html.parser").get_text(" ", strip=True), "location": (x.get("location") or {}).get("name")} for x in data.get("jobs", [])]
            elif lever:
                data = httpx.get(f"https://api.lever.co/v0/postings/{lever.group(1)}?mode=json", timeout=20).json()
                postings = [{"title": x.get("text"), "url": x.get("hostedUrl"), "content": x.get("descriptionPlain", ""), "location": (x.get("categories") or {}).get("location")} for x in data]
            for p in postings:
                title = p.get("title") or ""
                if not _is_relevant(title, p.get("content", "")): continue
                normalized = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()[:255]
                job = db.scalar(select(Job).where(Job.company_id == company.id, Job.normalized_title == normalized))
                if not job:
                    job = Job(company_id=company.id, title=title[:255], normalized_title=normalized, description=p.get("content", "")[:12000], location=p.get("location") or "Not specified", employment_type=_infer_type(title, p.get("content", "")), hiring_status="active", ppo_status=_ppo_status(p.get("content", "")), application_url=p.get("url"), last_verified_at=datetime.now(timezone.utc), required_skills=_extract_skills(p.get("content", "")))
                    db.add(job); db.flush(); count += 1
                source_url = p.get("url") or url
                if not db.scalar(select(JobSource).where(JobSource.job_id == job.id, JobSource.source_url == source_url)):
                    db.add(JobSource(job_id=job.id, source_name="Greenhouse" if match else "Lever", source_url=source_url, evidence_excerpt=p.get("content", "")[:1500]))
        except Exception:
            continue
    return count

def verify_job(db: Session, job: Job) -> dict:
    """A 200 response alone is not proof. Require job-specific text or an explicit closed signal."""
    url = job.application_url
    if not url:
        return {"status": "uncertain", "evidence": "No application URL available."}
    try:
        response = httpx.get(url, follow_redirects=True, timeout=20, headers={"User-Agent": "HireHuntAI/0.1 (personal job research)"})
        text = BeautifulSoup(response.text, "html.parser").get_text(" ", strip=True).lower()
        title = job.title.lower()
        closed_markers = ("no longer accepting applications", "job is no longer available", "position has been filled", "this job has expired", "application deadline has passed")
        if any(marker in text for marker in closed_markers):
            status, evidence = "closed", "Page contains an explicit closed/expired vacancy message."
        elif response.status_code == 200 and title[:35] in text:
            status, evidence = "active", "The fetched page contains the specific vacancy title."
        else:
            status, evidence = "uncertain", f"HTTP {response.status_code}; page did not provide sufficient job-specific evidence."
        job.hiring_status = status; job.last_verified_at = datetime.now(timezone.utc)
        db.add(JobVerification(job_id=job.id, status=status, http_status=response.status_code, evidence=evidence, checked_url=str(response.url)))
        return {"status": status, "evidence": evidence}
    except Exception as exc:
        evidence = f"Verification request failed: {str(exc)[:250]}"
        db.add(JobVerification(job_id=job.id, status="uncertain", evidence=evidence, checked_url=url))
        return {"status": "uncertain", "evidence": evidence}
