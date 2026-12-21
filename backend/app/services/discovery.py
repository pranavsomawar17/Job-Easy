"""Company-first, ATS-powered job discovery, verification, and persistence engine."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, object_session

from app.core.config import settings
from app.data.company_registry import (
    AGGREGATOR_DOMAINS,
    FALLBACK_THIRD_PARTY_DOMAINS,
    NOISE_DOMAINS,
    PUBLIC_ATS_DOMAINS,
    TARGET_COMPANIES,
)
from app.models import (
    AgentRun,
    Application,
    ApplicationTracker,
    CandidateProfile,
    CandidateSkill,
    Company,
    CompanyPipeline,
    CompanySource,
    Job,
    JobMatch,
    JobSource,
    JobVerification,
    Notification,
)
from app.services.matching import match_all
from app.services.ats_connectors import (
    detect_ats_from_url,
    fetch_ats_board_jobs,
    fetch_ats_job_detail,
    harvest_all_ats_boards,
)
from app.services.extractor import (
    CLOSED_MARKERS,
    USER_AGENT,
    classify_source_tier,
    clean_job_title,
    evaluate_job_relevance,
    extract_compensation,
    extract_duration,
    extract_eligibility,
    extract_full_job_record,
    extract_job_links_from_hub,
    extract_location,
    extract_skills,
    fetch_page_enrichment,
    host_matches,
    india_relevant,
    infer_domain,
    infer_employment_type,
    infer_experience_level,
    infer_work_mode,
    is_aggregator_host,
    is_public_ats_host,
    llm_rescue_missing_fields,
    match_company_in_registry,
    normalise_country,
    ppo_status,
)

# Backward-compatible helper aliases used by unit tests and startup backfill
_normalise_country = normalise_country
_india_relevant = india_relevant


def _stipend_details(content: str, title: str = "") -> dict[str, Any]:
    return extract_compensation(content, title)


def _search_tavily(
    query: str,
    max_results: int,
    include_domains: list[str] | None = None,
    exclude_domains: list[str] | None = None,
    days: int | None = 45,
) -> list[dict[str, Any]]:
    if not settings.tavily_api_key:
        return []
    payload: dict[str, Any] = {
        "api_key": settings.tavily_api_key,
        "query": query,
        "search_depth": "advanced",
        "max_results": max_results,
        "include_answer": False,
        "include_raw_content": False,
    }
    if days:
        payload["days"] = days
    if include_domains:
        payload["include_domains"] = include_domains
    if exclude_domains:
        payload["exclude_domains"] = exclude_domains
    response = httpx.post("https://api.tavily.com/search", json=payload, timeout=35)
    response.raise_for_status()
    return response.json().get("results", [])


def _normalized_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()[:255]


def _safe_pg_int(value: Any, max_val: int = 2_000_000_000) -> int | None:
    if value is None:
        return None
    try:
        num = int(value)
    except (TypeError, ValueError):
        return None
    if num <= 0 or num > max_val:
        return None
    return num


def _get_or_create_company(
    db: Session,
    company_name: str,
    website: str | None,
    careers_url: str | None,
    source_url: str,
    source_tier: str,
) -> tuple[Company, bool]:
    company = db.scalar(select(Company).where(Company.name.ilike(company_name)))
    created = False
    if not company:
        company = Company(
            name=company_name[:255],
            website=website,
            careers_url=careers_url or (source_url if source_tier != "third_party" else None),
            is_watched=False,
        )
        db.add(company)
        db.flush()
        created = True
    else:
        if website and not company.website:
            company.website = website
        if careers_url and (not company.careers_url or is_aggregator_host((urlparse(company.careers_url).hostname or ""))):
            company.careers_url = careers_url

    if source_url and source_tier != "third_party":
        existing_src = db.scalar(
            select(CompanySource).where(CompanySource.company_id == company.id, CompanySource.url == source_url)
        )
        if not existing_src:
            db.add(
                CompanySource(
                    company_id=company.id,
                    source_type="official_careers" if source_tier == "official_company" else "ats_board",
                    url=source_url[:1200],
                )
            )
    return company, created


def _has_job_location_conflict(session: Session, job: Job, new_location: str) -> bool:
    """Return True if updating job.location to new_location conflicts with uq_job_company_title_location."""
    existing = session.scalar(
        select(Job).where(
            Job.company_id == job.company_id,
            Job.normalized_title == job.normalized_title,
            Job.location == new_location,
            *([Job.id != job.id] if job.id is not None else []),
        )
    )
    if existing is not None:
        return True
    for obj in (*session.dirty, *session.new):
        if (
            isinstance(obj, Job)
            and obj is not job
            and obj.company_id == job.company_id
            and obj.normalized_title == job.normalized_title
            and obj.location == new_location
        ):
            return True
    return False


def _persist_extracted_job(
    db: Session,
    record: dict[str, Any],
    source_name: str,
) -> tuple[bool, bool, Company | None]:
    """Upsert Company + Job + JobSource from an extracted normalized record."""
    url = record["url"]
    title = record["title"][:255]
    normalized = _normalized_title(title)
    if not normalized:
        return False, False, None

    company, company_created = _get_or_create_company(
        db=db,
        company_name=record["company_name"],
        website=record.get("company_website"),
        careers_url=record.get("careers_url"),
        source_url=url,
        source_tier=record["source_tier"],
    )

    # Deduplicate by (company_id, normalized_title, location), fallback to (company_id, normalized_title) or URL
    rec_location = str(record.get("location") or "Not specified")[:255]
    job = db.scalars(
        select(Job).where(
            Job.company_id == company.id,
            Job.normalized_title == normalized,
            Job.location == rec_location,
        )
    ).first()
    if not job:
        job = db.scalars(
            select(Job).where(Job.company_id == company.id, Job.normalized_title == normalized)
        ).first()
    if not job:
        job = db.scalars(select(Job).where(Job.application_url == url)).first()

    # Do not overwrite an existing official/ATS job with a 3rd-party duplicate
    if job and job.source_tier in {"official_company", "company_ats"} and record["source_tier"] == "third_party":
        return company_created, False, company

    job_created = False
    is_verified_source = record["source_tier"] == "company_ats" or record.get("verified_live")
    hiring_status = "active" if is_verified_source else "uncertain"
    verified_at = datetime.now(timezone.utc) if is_verified_source else None

    if not job:
        job = Job(
            company_id=company.id,
            title=title,
            normalized_title=normalized,
            description=record.get("description") or "",
            domain=record.get("domain") or "Software Engineering",
            location=record.get("location") or "Not specified",
            country=record.get("country") or "India",
            work_mode=record.get("work_mode"),
            employment_type=record.get("employment_type") or "internship",
            experience_level=record.get("experience_level"),
            required_skills=record.get("required_skills") or [],
            eligibility=record.get("eligibility") or {},
            stipend_status=record.get("stipend_status") or "undisclosed",
            stipend_min=_safe_pg_int(record.get("stipend_min"), 1_000_000),
            stipend_max=_safe_pg_int(record.get("stipend_max"), 1_000_000),
            currency=record.get("currency"),
            stipend_period=record.get("stipend_period"),
            stipend_evidence=record.get("stipend_evidence"),
            ctc_min=_safe_pg_int(record.get("ctc_min"), 50_000_000),
            ctc_max=_safe_pg_int(record.get("ctc_max"), 50_000_000),
            ctc_currency=record.get("ctc_currency"),
            ctc_evidence=record.get("ctc_evidence"),
            compensation_type=record.get("compensation_type"),
            source_tier=record.get("source_tier"),
            relevance_score=record.get("relevance_score"),
            duration=record.get("duration"),
            ppo_status=record.get("ppo_status") or "unknown",
            hiring_status=hiring_status,
            application_url=url[:1200],
            published_at=record.get("published_at"),
            deadline_at=record.get("deadline_at"),
            last_verified_at=verified_at,
        )
        db.add(job)
        db.flush()
        job_created = True
    else:
        # Enrich existing job safely without violating unique (company_id, normalized_title, location)
        new_loc = str(record.get("location") or "").strip()[:255]
        if job.location in (None, "", "Not specified") and new_loc and new_loc != "Not specified":
            if not _has_job_location_conflict(db, job, new_loc):
                job.location = new_loc
        if record.get("description") and len(record["description"]) > len(job.description or ""):
            job.description = record["description"]
        for attr in ("work_mode", "experience_level", "duration", "published_at", "deadline_at"):
            if getattr(job, attr) is None and record.get(attr) is not None:
                setattr(job, attr, record[attr])
        if record.get("domain") and (not job.domain or job.domain == "Software / Technology"):
            job.domain = record["domain"]
        if record.get("required_skills") and len(record["required_skills"]) > len(job.required_skills or []):
            job.required_skills = record["required_skills"]
        if record.get("eligibility") and len(record["eligibility"]) > len(job.eligibility or {}):
            job.eligibility = record["eligibility"]
        if record.get("ppo_status") in {"confirmed", "indicated"} and job.ppo_status == "unknown":
            job.ppo_status = record["ppo_status"]
        # Enrich stipend & CTC fields without erasing known figures
        int_caps = {"stipend_min": 1_000_000, "stipend_max": 1_000_000, "ctc_min": 50_000_000, "ctc_max": 50_000_000}
        for key in (
            "stipend_min", "stipend_max", "currency", "stipend_period", "stipend_evidence",
            "ctc_min", "ctc_max", "ctc_currency", "ctc_evidence", "compensation_type",
        ):
            val = _safe_pg_int(record.get(key), int_caps[key]) if key in int_caps else record.get(key)
            if val is not None and getattr(job, key) is None:
                setattr(job, key, val)
        if record.get("stipend_status") and record["stipend_status"] != "undisclosed":
            job.stipend_status = record["stipend_status"]
        # Official / ATS source upgrades third-party source metadata and application link
        tier_rank = {"official_company": 0, "company_ats": 1, "third_party": 2}
        if tier_rank.get(record["source_tier"], 2) <= tier_rank.get(job.source_tier or "third_party", 2):
            job.source_tier = record["source_tier"]
            job.application_url = url[:1200]
        if record.get("relevance_score") is not None:
            job.relevance_score = max(job.relevance_score or 0.0, record["relevance_score"])
        if is_verified_source and job.hiring_status == "uncertain":
            job.hiring_status = "active"
            job.last_verified_at = verified_at

    if not db.scalar(select(JobSource).where(JobSource.job_id == job.id, JobSource.source_url == url)):
        db.add(
            JobSource(
                job_id=job.id,
                source_name=source_name[:100],
                source_url=url[:1200],
                evidence_excerpt=(record.get("description") or "")[:1500],
            )
        )
    return company_created, job_created, company


def _save_result(
    db: Session,
    item: dict[str, Any],
    company_hint: dict | None = None,
    source_name: str | None = None,
    enrich_live: bool = False,
) -> tuple[bool, bool]:
    """Backward-compatible single-item ingestion helper used by tests and direct saves."""
    url = item.get("url", "")
    if not url.startswith(("http://", "https://")):
        return False, False
    title = (item.get("title") or "Opportunity").strip()[:255]
    content = (item.get("content") or "")[:12000]
    location = item.get("location") or "Not specified"

    if company_hint:
        host = (urlparse(url).hostname or "").lower().removeprefix("www.")
        domains = [company_hint["domain"], *(company_hint.get("extra_domains") or [])]
        on_employer = any(host_matches(host, d) for d in domains)
        on_ats = is_public_ats_host(host)
        on_agg = is_aggregator_host(host)
        if not on_employer and not (on_ats or (on_agg and source_name == "Job aggregator")):
            return False, False
        if not on_employer:
            names = [company_hint["name"], *(company_hint.get("aliases") or [])]
            if not any(n.lower() in f"{title} {content}".lower() for n in names):
                return False, False

    record = extract_full_job_record(
        url=url,
        raw_title=title,
        raw_content=content,
        raw_location=location,
        company_hint=company_hint,
        structured_salary=item.get("structured_salary"),
        structured_workplace=item.get("workplace"),
        structured_employment_type=item.get("employment_type"),
        structured_org=item.get("structured_org"),
        structured_published=item.get("published_at"),
        enrich_live=enrich_live,
    )
    if record.get("closed") or record.get("is_hub"):
        return False, False

    valid, rel_score, _ = evaluate_job_relevance(
        title=record["title"],
        description=record["description"],
        url=record["url"],
        location=record["location"],
        domain=record["domain"],
        employment_type=record["employment_type"],
        eligibility=record["eligibility"],
        source_tier=record["source_tier"],
        published_at=record.get("published_at"),
        deadline_at=record.get("deadline_at"),
    )
    if not valid:
        return False, False
    record["relevance_score"] = rel_score
    c_created, j_created, _ = _persist_extracted_job(db, record, source_name or "Official company careers")
    return c_created, j_created


# ---------------------------------------------------------------------------
# Profile-Driven Query Planner & Multi-Phase Discovery Runner
# ---------------------------------------------------------------------------

def _build_search_plan(
    db: Session,
    profile: CandidateProfile | None,
    skills: list[str],
    query: str | None,
    locations: list[str] | None,
    include_third_party: bool,
) -> list[dict[str, Any]]:
    """Create targeted search tasks prioritizing ATS portals & official websites."""
    locs = locations or (profile.preferred_locations if profile else ["India", "Bengaluru", "Pune", "Remote India"])
    loc_clause = " OR ".join(f'"{l}"' for l in locs[:4] if l.lower() != "india")
    india_loc_str = f"India ({loc_clause})" if loc_clause else "India"
    domains = (profile.preferred_domains if profile else None) or [
        "Software Engineering",
        "Backend Development",
        "AI / ML",
        "Data Analytics",
    ]
    top_skills = " OR ".join(skills[:4]) if skills else "Python Java SQL React"
    grad_hint = str(profile.graduation_year) if (profile and profile.graduation_year) else ""

    tasks: list[dict[str, Any]] = []

    # 1. Public ATS searches (Greenhouse, Lever, Ashby, SmartRecruiters, Workday, Workable, Recruitee)
    core_ats = [
        "boards.greenhouse.io", "job-boards.greenhouse.io", "jobs.lever.co",
        "jobs.ashbyhq.com", "jobs.smartrecruiters.com", "apply.workable.com",
        "recruitee.com", "myworkdayjobs.com",
    ]
    other_ats = [
        "oraclecloud.com", "successfactors.com", "icims.com",
        "eightfold.ai", "darwinbox.in", "zohorecruit.in", "rippling.com",
    ]
    if query:
        tasks.append({
            "query": f"{query} (intern OR internship OR graduate OR fresher OR entry level) {india_loc_str}",
            "include_domains": core_ats,
            "max_results": 10,
            "kind": "ats",
        })
        tasks.append({
            "query": f"{query} (intern OR graduate OR software) India",
            "include_domains": other_ats,
            "max_results": 6,
            "kind": "ats",
        })
    else:
        tasks.append({
            "query": f"(intern OR internship OR \"software engineer\" OR \"new grad\" OR fresher) ({top_skills}) {india_loc_str} {grad_hint}".strip(),
            "include_domains": core_ats[:5],
            "max_results": 10,
            "kind": "ats",
        })
        tasks.append({
            "query": f"(intern OR \"graduate engineer\" OR trainee OR analyst) (backend OR AI OR ML OR data OR frontend OR software) {india_loc_str}",
            "include_domains": [*core_ats[5:], *other_ats[:5]],
            "max_results": 8,
            "kind": "ats",
        })

    # 2. Target & User-Watched Official Company Domain Batches (4-5 batches instead of 27 sequential calls!)
    watched_companies = list(
        db.scalars(
            select(Company).outerjoin(CompanyPipeline, CompanyPipeline.company_id == Company.id).where(
                (Company.is_watched.is_(True)) | (CompanyPipeline.status.in_(["shortlisted", "applied"]))
            )
        ).all()
    )
    company_domains: list[str] = []
    for wc in watched_companies:
        for u in (wc.website, wc.careers_url):
            if u and u.startswith("http"):
                h = (urlparse(u).hostname or "").lower().removeprefix("www.")
                if h and not is_aggregator_host(h) and h not in company_domains:
                    company_domains.append(h)
    for entry in TARGET_COMPANIES:
        if entry.get("ats"):
            continue
        d = entry["domain"].lower()
        if d not in company_domains:
            company_domains.append(d)

    role_clause = f"({query})" if query else '(intern OR internship OR "graduate engineer" OR trainee OR fresher OR "entry level")'
    batch_size = 9
    for idx in range(0, min(len(company_domains), 45), batch_size):
        batch = company_domains[idx:idx + batch_size]
        tasks.append({
            "query": f"{role_clause} (careers OR jobs OR apply) {india_loc_str}",
            "include_domains": batch,
            "max_results": 8,
            "kind": "official",
            "days": 45,
        })

    # 3. Broad Official Career-Site Web Search (explicitly EXCLUDING all aggregators & noise!)
    excluded = sorted(AGGREGATOR_DOMAINS | NOISE_DOMAINS)
    if query:
        tasks.append({
            "query": f"{query} careers jobs (intern OR graduate OR fresher OR apply) {india_loc_str}",
            "exclude_domains": excluded,
            "max_results": 10,
            "kind": "official",
            "days": 30,
        })
    else:
        for domain in domains[:3]:
            tasks.append({
                "query": f'"{domain}" (internship OR "graduate engineer" OR fresher OR "entry level") (apply OR responsibilities OR qualifications) India',
                "exclude_domains": excluded,
                "max_results": 8,
                "kind": "official",
                "days": 30,
            })

    # 4. Controlled 3rd-Party Fallback (bounded share later)
    if include_third_party:
        tp_q = f"{query} intern OR fresher {india_loc_str}" if query else f"({domains[0]} OR {top_skills}) internship OR fresher {india_loc_str}"
        tasks.append({
            "query": tp_q,
            "include_domains": FALLBACK_THIRD_PARTY_DOMAINS,
            "max_results": 8,
            "kind": "third_party",
            "days": 30,
        })

    return tasks


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def cleanup_stale_jobs(
    db: Session,
    max_age_days: int = 45,
    remove_closed: bool = True,
    unverified_age_days: int = 21,
) -> dict[str, Any]:
    """Remove closed, expired, stale, duplicate, or low-quality untracked jobs so the feed stays fresh."""
    now = datetime.now(timezone.utc)
    protected_ids: set[int] = set(
        x for x in db.scalars(select(ApplicationTracker.job_id).where(ApplicationTracker.job_id.is_not(None))).all() if x is not None
    )
    protected_ids.update(
        x for x in db.scalars(select(Application.job_id).where(Application.job_id.is_not(None))).all() if x is not None
    )

    jobs = list(db.scalars(select(Job).order_by(Job.created_at.desc())).all())
    breakdown = {"closed_or_expired": 0, "stale_old": 0, "low_quality": 0, "duplicates": 0}
    to_delete: dict[int, Job] = {}

    tier_rank = {"official_company": 0, "company_ats": 1, "third_party": 2}
    status_rank = {"active": 0, "uncertain": 1, "closed": 2}

    kept_candidates: list[Job] = []
    for job in jobs:
        if job.id in protected_ids:
            kept_candidates.append(job)
            continue

        pub = _as_utc(job.published_at)
        dl = _as_utc(job.deadline_at)
        created = _as_utc(job.created_at) or now
        verified = _as_utc(job.last_verified_at)

        if (remove_closed and job.hiring_status == "closed") or (dl is not None and dl < now):
            to_delete[job.id] = job
            breakdown["closed_or_expired"] += 1
            continue

        is_recently_verified = verified is not None and (now - verified).days <= unverified_age_days
        is_stale = False
        if pub is not None and (now - pub).days > max_age_days:
            is_stale = True
        elif pub is None:
            age_days = (now - created).days
            if job.source_tier == "third_party" and age_days > 14 and not is_recently_verified:
                is_stale = True
            elif job.hiring_status == "uncertain" and age_days > unverified_age_days and not is_recently_verified:
                is_stale = True
            elif age_days > max_age_days and not is_recently_verified:
                is_stale = True

        if is_stale:
            to_delete[job.id] = job
            breakdown["stale_old"] += 1
            continue

        comp_name = job.company.name if job.company else None
        valid, _, _ = evaluate_job_relevance(
            title=job.title or "",
            description=job.description or "",
            url=job.application_url or "https://company.com",
            location=job.location or "Not specified",
            domain=job.domain or "",
            employment_type=job.employment_type or "internship",
            eligibility=job.eligibility or {},
            source_tier=job.source_tier or "third_party",
            published_at=pub,
            deadline_at=dl,
            company_name=comp_name,
        )
        if not valid:
            to_delete[job.id] = job
            breakdown["low_quality"] += 1
            continue

        kept_candidates.append(job)

    # Deduplicate remaining rows sharing (company_id, normalized_title)
    groups: dict[tuple[int, str], list[Job]] = {}
    for job in kept_candidates:
        groups.setdefault((job.company_id, job.normalized_title), []).append(job)

    for grp in groups.values():
        if len(grp) <= 1:
            continue
        grp.sort(
            key=lambda j: (
                0 if j.id in protected_ids else 1,
                tier_rank.get(j.source_tier or "third_party", 2),
                status_rank.get(j.hiring_status or "uncertain", 1),
                0 if (j.location and j.location != "Not specified") else 1,
                -(_as_utc(j.updated_at) or now).timestamp(),
            )
        )
        for dup in grp[1:]:
            if dup.id not in protected_ids and dup.id not in to_delete:
                to_delete[dup.id] = dup
                breakdown["duplicates"] += 1

    delete_ids = list(to_delete.keys())
    if delete_ids:
        db.execute(delete(JobMatch).where(JobMatch.job_id.in_(delete_ids)))
        for notif in db.scalars(select(Notification).where(Notification.related_job_id.in_(delete_ids))).all():
            notif.related_job_id = None
        for job in to_delete.values():
            db.delete(job)
        db.commit()

    remaining = len(jobs) - len(delete_ids)
    return {
        "deleted": len(delete_ids),
        "remaining": remaining,
        "breakdown": breakdown,
        "message": (
            f"Removed {len(delete_ids)} old/cluttered job(s) "
            f"({breakdown['closed_or_expired']} closed/expired, {breakdown['stale_old']} stale, "
            f"{breakdown['low_quality']} low-signal, {breakdown['duplicates']} duplicates); "
            f"{remaining} clean listing(s) remain."
        ),
    }


def _select_diverse_records(
    records: list[tuple[dict[str, Any], str]],
    cap: int,
    per_company_cap: int = 6,
) -> list[tuple[dict[str, Any], str]]:
    """Interleave candidates round-robin by company so one large ATS board cannot monopolize the feed."""
    if len(records) <= cap:
        return records
    buckets: dict[str, list[tuple[dict[str, Any], str]]] = {}
    for rec, sname in records:
        key = (rec.get("company_name") or "unknown").strip().lower()
        buckets.setdefault(key, []).append((rec, sname))

    company_order = sorted(
        buckets.keys(),
        key=lambda k: buckets[k][0][0].get("relevance_score", 0.0),
        reverse=True,
    )
    selected: list[tuple[dict[str, Any], str]] = []
    counts: dict[str, int] = {k: 0 for k in company_order}
    while len(selected) < cap:
        progressed = False
        for key in company_order:
            if len(selected) >= cap:
                break
            if counts[key] >= per_company_cap or not buckets[key]:
                continue
            selected.append(buckets[key].pop(0))
            counts[key] += 1
            progressed = True
        if not progressed:
            break
    return selected


def run_discovery(
    db: Session,
    query: str | None,
    locations: list[str] | None,
    max_results: int,
    include_third_party: bool = True,
    max_third_party_ratio: float = 0.25,
    existing_run_id: int | None = None,
) -> dict[str, Any]:
    run = db.get(AgentRun, existing_run_id) if existing_run_id is not None else None
    if run is not None:
        run.status = "running"
        run.started_at = run.started_at or datetime.now(timezone.utc)
        db.commit()
    else:
        run = AgentRun(
            agent_name="company_first_discovery",
            status="running",
            started_at=datetime.now(timezone.utc),
            items_found=0,
        )
        db.add(run)
        db.flush()
    run_id_hint = existing_run_id if existing_run_id is not None else run.id
    run_started_at = run.started_at

    profile = db.scalar(select(CandidateProfile).order_by(CandidateProfile.id))
    skills = (
        [s.name for s in db.scalars(select(CandidateSkill).where(CandidateSkill.candidate_id == profile.id)).all()]
        if profile
        else []
    )
    if profile and profile.resume_text and len(skills) < 8:
        resume_skills = extract_skills(profile.resume_text)
        for rs in resume_skills:
            if rs not in skills:
                skills.append(rs)

    if not settings.tavily_api_key:
        run.status = "needs_configuration"
        run.error_message = "Set TAVILY_API_KEY in the backend .env file to enable live web discovery."
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        return {
            "run_id": run.id,
            "status": run.status,
            "companies_found": 0,
            "jobs_found": 0,
            "message": run.error_message,
        }

    search_errors: list[str] = []
    profile_domains = (profile.preferred_domains if profile else None) or []
    profile_grad_year = profile.graduation_year if profile else None

    try:
        # Step 1: Collect Direct ATS Board Harvests (registry + DB companies with ATS links)
        board_entries: list[tuple[dict[str, str], dict | None]] = []
        seen_boards: set[tuple[str, str]] = set()
        for entry in TARGET_COMPANIES:
            ats_cfg = entry.get("ats")
            if ats_cfg:
                key = (ats_cfg["provider"], ats_cfg["board"].lower())
                if key not in seen_boards:
                    seen_boards.add(key)
                    board_entries.append((ats_cfg, entry))
        for db_comp in db.scalars(select(Company)).all():
            urls_to_check = [db_comp.careers_url or "", *(s.url for s in db_comp.sources)]
            for u in urls_to_check:
                cfg = detect_ats_from_url(u)
                if cfg:
                    key = (cfg["provider"], cfg["board"].lower())
                    if key not in seen_boards:
                        seen_boards.add(key)
                        hint = match_company_in_registry(u, db_comp.name) or {
                            "name": db_comp.name,
                            "domain": (urlparse(db_comp.website or "").hostname or "").removeprefix("www.") or "",
                            "careers_url": db_comp.careers_url or u,
                        }
                        board_entries.append((cfg, hint))

        # Step 2: Run Direct ATS Harvest + Concurrent Tavily Search Plan in Parallel
        search_plan = _build_search_plan(db, profile, skills, query, locations, include_third_party)
        ats_raw_items: list[dict[str, Any]] = []
        tavily_raw_items: list[dict[str, Any]] = []

        with ThreadPoolExecutor(max_workers=8) as pool:
            ats_future = pool.submit(harvest_all_ats_boards, board_entries, 8)
            tavily_futures = {
                pool.submit(
                    _search_tavily,
                    task["query"],
                    min(task["max_results"], max(6, max_results)),
                    task.get("include_domains"),
                    task.get("exclude_domains"),
                    task.get("days", 45),
                ): task
                for task in search_plan
            }
            try:
                ats_raw_items = ats_future.result() or []
            except Exception as exc:
                search_errors.append(f"ATS harvest: {str(exc)[:100]}")

            for fut in as_completed(tavily_futures):
                task = tavily_futures[fut]
                try:
                    for item in fut.result() or []:
                        item["_kind"] = task["kind"]
                        tavily_raw_items.append(item)
                except Exception as exc:
                    search_errors.append(f'{task["kind"]} search: {str(exc)[:100]}')

        # Step 3: Deduplicate Tavily URLs, prioritizing Official & ATS before 3rd-party
        url_map: dict[str, dict[str, Any]] = {}
        kind_rank = {"ats": 0, "official": 1, "third_party": 2}
        for item in tavily_raw_items:
            u = (item.get("url") or "").strip()
            if not u.startswith(("http://", "https://")):
                continue
            host = (urlparse(u).hostname or "").lower().removeprefix("www.")
            if any(host_matches(host, nd) for nd in NOISE_DOMAINS):
                continue
            prev = url_map.get(u)
            if not prev or kind_rank.get(item.get("_kind", "official"), 1) < kind_rank.get(prev.get("_kind", "official"), 1):
                url_map[u] = item

        # Keep URLs already covered by direct ATS harvest separate
        ats_urls = {(it.get("url") or "").strip() for it in ats_raw_items}
        tavily_items_to_enrich = [it for u, it in url_map.items() if u not in ats_urls]
        tavily_items_to_enrich.sort(key=lambda it: kind_rank.get(it.get("_kind", "official"), 1))

        # Step 4: Concurrently Enrich Tavily Results (ATS JSON detail OR Live Webpage + JSON-LD + Hub Links)
        enriched_candidates: list[tuple[dict[str, Any], str]] = []
        snowball_boards: list[tuple[dict[str, str], dict | None]] = []

        def _enrich_item(item: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
            url = item["url"]
            hint = match_company_in_registry(url, item.get("title", ""), item.get("content", ""))
            ats_cfg = detect_ats_from_url(url)
            if ats_cfg:
                key = (ats_cfg["provider"], ats_cfg["board"].lower())
                if key not in seen_boards:
                    snowball_boards.append((ats_cfg, hint))
                detail = fetch_ats_job_detail(url, company_hint=hint)
                if detail:
                    rec = extract_full_job_record(
                        url=detail["url"],
                        raw_title=detail["title"],
                        raw_content=detail["content"],
                        raw_location=detail["location"],
                        company_hint=hint,
                        structured_salary=detail.get("structured_salary"),
                        structured_workplace=detail.get("workplace"),
                        structured_employment_type=detail.get("employment_type"),
                        structured_org=detail.get("structured_org"),
                        structured_published=detail.get("published_at"),
                        enrich_live=False,
                    )
                    return [(rec, detail["source_name"])]

            rec = extract_full_job_record(
                url=url,
                raw_title=item.get("title") or "Opportunity",
                raw_content=item.get("content") or "",
                raw_location=item.get("location"),
                company_hint=hint,
                enrich_live=True,
            )
            if rec.get("is_hub") and rec.get("raw_html"):
                sub_links = extract_job_links_from_hub(rec["url"], rec["raw_html"], company_hint=hint, limit=5)
                hub_records: list[tuple[dict[str, Any], str]] = []
                for sub_u in sub_links:
                    if sub_u in url_map or sub_u in ats_urls:
                        continue
                    sub_ats = detect_ats_from_url(sub_u)
                    if sub_ats:
                        key = (sub_ats["provider"], sub_ats["board"].lower())
                        if key not in seen_boards:
                            snowball_boards.append((sub_ats, hint))
                    sub_rec = extract_full_job_record(
                        url=sub_u,
                        raw_title=item.get("title") or "Opportunity",
                        raw_content="",
                        company_hint=hint,
                        enrich_live=True,
                    )
                    if not sub_rec.get("closed") and not sub_rec.get("is_hub"):
                        hub_records.append((sub_rec, "Official company careers"))
                return hub_records

            if rec.get("closed"):
                return []
            sname = (
                "Job aggregator"
                if rec["source_tier"] == "third_party"
                else ("Company ATS" if rec["source_tier"] == "company_ats" else "Official company careers")
            )
            return [(rec, sname)]

        # Cap live HTTP fetches per run for predictable latency
        with ThreadPoolExecutor(max_workers=10) as pool:
            for res_list in pool.map(_enrich_item, tavily_items_to_enrich[:55]):
                enriched_candidates.extend(res_list)

        # Step 5: Snowball newly discovered ATS boards (up to 8 new boards)
        unique_snowball: list[tuple[dict[str, str], dict | None]] = []
        for cfg, hint in snowball_boards:
            key = (cfg["provider"], cfg["board"].lower())
            if key not in seen_boards:
                seen_boards.add(key)
                unique_snowball.append((cfg, hint))
        if unique_snowball:
            ats_raw_items.extend(harvest_all_ats_boards(unique_snowball[:8], max_workers=6))

        # Convert direct ATS items into normalized extracted records
        for item in ats_raw_items:
            if not item.get("url"):
                continue
            hint = item.get("company_hint") or match_company_in_registry(
                item["url"], item.get("title", ""), item.get("content", "")
            )
            rec = extract_full_job_record(
                url=item["url"],
                raw_title=item.get("title") or "Opportunity",
                raw_content=item.get("content") or "",
                raw_location=item.get("location"),
                company_hint=hint,
                structured_salary=item.get("structured_salary"),
                structured_workplace=item.get("workplace"),
                structured_employment_type=item.get("employment_type"),
                structured_org=item.get("structured_org"),
                structured_published=item.get("published_at"),
                enrich_live=False,
            )
            if not rec.get("closed") and not rec.get("is_hub"):
                enriched_candidates.append((rec, item.get("source_name") or "Company ATS"))

        # Step 6: Validate relevance, separate official/ATS vs 3rd-party, enforce source ratio
        official_records: list[tuple[dict[str, Any], str]] = []
        ats_records: list[tuple[dict[str, Any], str]] = []
        third_party_records: list[tuple[dict[str, Any], str]] = []

        seen_record_urls: set[str] = set()
        for rec, sname in enriched_candidates:
            u = rec["url"]
            if u in seen_record_urls:
                continue
            seen_record_urls.add(u)

            valid, rel_score, _ = evaluate_job_relevance(
                title=rec["title"],
                description=rec["description"],
                url=u,
                location=rec["location"],
                domain=rec["domain"],
                employment_type=rec["employment_type"],
                eligibility=rec["eligibility"],
                source_tier=rec["source_tier"],
                published_at=rec.get("published_at"),
                deadline_at=rec.get("deadline_at"),
                profile_domains=profile_domains,
                profile_skills=skills,
                profile_grad_year=profile_grad_year,
                query=query,
                company_name=rec.get("company_name"),
            )
            if not valid:
                continue
            rec["relevance_score"] = rel_score
            if rec["source_tier"] == "official_company":
                official_records.append((rec, sname))
            elif rec["source_tier"] == "company_ats":
                ats_records.append((rec, sname))
            else:
                third_party_records.append((rec, sname))

        official_records.sort(key=lambda x: x[0]["relevance_score"], reverse=True)
        ats_records.sort(key=lambda x: x[0]["relevance_score"], reverse=True)
        third_party_records.sort(key=lambda x: x[0]["relevance_score"], reverse=True)

        # Save official company website jobs and company ATS jobs first with company diversity
        companies_found = jobs_found = official_jobs = ats_jobs = aggregator_jobs = 0
        primary_cap = max(25, max_results * 2)
        combined_primary = official_records[:primary_cap] + ats_records[:primary_cap]
        combined_primary.sort(key=lambda x: x[0]["relevance_score"], reverse=True)
        selected_primary = _select_diverse_records(
            combined_primary,
            primary_cap,
            per_company_cap=primary_cap if query else 6,
        )

        selected_third_party: list[tuple[dict[str, Any], str]] = []
        primary_estimate = len(selected_primary)
        if include_third_party and max_third_party_ratio > 0:
            if primary_estimate == 0:
                tp_limit = min(4, max_results)
            else:
                tp_limit = max(2, int((primary_estimate * max_third_party_ratio) / max(0.05, 1.0 - max_third_party_ratio)))
                tp_limit = min(tp_limit, max(3, max_results // 2))
            selected_third_party = third_party_records[:tp_limit]

        # Concurrent LLM field rescue ONLY on up to 12 selected candidates that still miss compensation/skills/location
        if settings.openai_api_key:
            rescue_pool = [rec for rec, _ in (selected_primary + selected_third_party)][:12]
            with ThreadPoolExecutor(max_workers=6) as pool:
                future_to_rec = {
                    pool.submit(
                        llm_rescue_missing_fields,
                        rec["title"],
                        rec["description"],
                        {
                            "stipend_status": rec["stipend_status"],
                            "ctc_min": rec["ctc_min"],
                            "required_skills": rec["required_skills"],
                            "location": rec["location"],
                        },
                    ): rec
                    for rec in rescue_pool
                }
                for fut, rec in future_to_rec.items():
                    try:
                        rescued = fut.result() or {}
                    except Exception:
                        continue
                    if not rescued:
                        continue
                    if rescued.get("location") and rec["location"] == "Not specified":
                        loc, ctry = extract_location(str(rescued["location"]), rec["title"], rec["description"])
                        rec["location"], rec["country"] = loc, ctry
                    if not rec.get("work_mode") and rescued.get("work_mode") in {"remote", "hybrid", "onsite"}:
                        rec["work_mode"] = rescued["work_mode"]
                    if not rec["required_skills"] and isinstance(rescued.get("skills"), list):
                        rec["required_skills"] = [str(s).strip() for s in rescued["skills"] if str(s).strip()][:20]
                    if rec["stipend_min"] is None and rescued.get("stipend_min_monthly"):
                        try:
                            smin = _safe_pg_int(rescued["stipend_min_monthly"], 1_000_000)
                            smax = _safe_pg_int(rescued.get("stipend_max_monthly") or smin, 1_000_000) or smin
                            if smin:
                                rec.update({
                                    "stipend_status": "paid",
                                    "stipend_min": min(smin, smax),
                                    "stipend_max": max(smin, smax),
                                    "stipend_period": "monthly",
                                    "currency": rescued.get("currency") or rec.get("currency") or "INR",
                                    "compensation_type": "both" if rec.get("ctc_min") else "stipend",
                                })
                        except (TypeError, ValueError):
                            pass
                    if rec["ctc_min"] is None and rescued.get("ctc_min_annual"):
                        try:
                            cmin = _safe_pg_int(rescued["ctc_min_annual"], 50_000_000)
                            cmax = _safe_pg_int(rescued.get("ctc_max_annual") or cmin, 50_000_000) or cmin
                            if cmin:
                                rec.update({
                                    "stipend_status": "paid",
                                    "ctc_min": min(cmin, cmax),
                                    "ctc_max": max(cmin, cmax),
                                    "ctc_currency": rescued.get("currency") or "INR",
                                    "compensation_type": "both" if rec.get("stipend_min") else "ctc",
                                })
                        except (TypeError, ValueError):
                            pass

        cleanup_summary = cleanup_stale_jobs(db)

        for rec, sname in selected_primary:
            c_new, j_new, _ = _persist_extracted_job(db, rec, sname)
            companies_found += int(c_new)
            jobs_found += int(j_new)
            if rec["source_tier"] == "official_company":
                official_jobs += int(j_new)
            else:
                ats_jobs += int(j_new)

        for rec, sname in selected_third_party:
            c_new, j_new, _ = _persist_extracted_job(db, rec, sname)
            companies_found += int(c_new)
            jobs_found += int(j_new)
            aggregator_jobs += int(j_new)

        if profile is not None and jobs_found > 0:
            match_all(db)

        run.status = "failed" if (jobs_found == 0 and len(enriched_candidates) == 0 and len(search_errors) >= len(search_plan)) else "completed"
        run.items_found = jobs_found
        run.error_message = "; ".join(search_errors[:8]) if search_errors else None
        run.finished_at = datetime.now(timezone.utc)
        run.metadata_json = {
            "official_jobs": official_jobs,
            "ats_jobs": ats_jobs,
            "aggregator_jobs": aggregator_jobs,
            "ats_boards_checked": len(board_entries) + len(unique_snowball[:8]),
            "candidates_evaluated": len(enriched_candidates),
            "pruned_old_jobs": cleanup_summary.get("deleted", 0),
            "search_errors": len(search_errors),
        }
        db.commit()
        warning = f" ({len(search_errors)} search requests failed)" if search_errors else ""
        pruned_note = f" Pruned {cleanup_summary['deleted']} old listing(s)." if cleanup_summary.get("deleted") else ""
        return {
            "run_id": run.id,
            "status": run.status,
            "companies_found": companies_found,
            "jobs_found": jobs_found,
            "message": (
                f"Discovery completed: {official_jobs} from official company websites, "
                f"{ats_jobs} from company ATS portals, and {aggregator_jobs} from 3rd-party job boards "
                f"(checked {len(board_entries) + len(unique_snowball[:8])} direct ATS boards).{pruned_note}{warning}"
            ),
        }
    except Exception as exc:
        db.rollback()
        target_run = db.get(AgentRun, run_id_hint) if run_id_hint is not None else None
        if target_run is None:
            target_run = AgentRun(
                agent_name="company_first_discovery",
                status="failed",
                started_at=run_started_at,
                finished_at=datetime.now(timezone.utc),
                items_found=0,
                error_message=str(exc)[:1000],
            )
            db.add(target_run)
        else:
            target_run.status = "failed"
            target_run.items_found = 0
            target_run.error_message = str(exc)[:1000]
            target_run.finished_at = datetime.now(timezone.utc)
        db.commit()
        return {
            "run_id": target_run.id,
            "status": "failed",
            "companies_found": 0,
            "jobs_found": 0,
            "message": str(exc)[:500],
        }


def extract_ats_jobs(db: Session, company: Company) -> int:
    """Harvest public ATS feeds (Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Recruitee, Workday) for one company."""
    urls = [company.careers_url or ""] + [s.url for s in company.sources]
    hint = match_company_in_registry(company.careers_url or "", company.name) or {
        "name": company.name,
        "domain": (urlparse(company.website or "").hostname or "").removeprefix("www.") or "",
        "careers_url": company.careers_url,
    }
    configs: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    if isinstance(hint, dict) and hint.get("ats"):
        cfg = hint["ats"]
        seen.add((cfg["provider"], cfg["board"].lower()))
        configs.append(cfg)
    for u in urls:
        cfg = detect_ats_from_url(u)
        if cfg and (cfg["provider"], cfg["board"].lower()) not in seen:
            seen.add((cfg["provider"], cfg["board"].lower()))
            configs.append(cfg)

    count = 0
    for cfg in configs:
        for item in fetch_ats_board_jobs(cfg, company_hint=hint):
            rec = extract_full_job_record(
                url=item["url"],
                raw_title=item.get("title") or "Opportunity",
                raw_content=item.get("content") or "",
                raw_location=item.get("location"),
                company_hint=hint,
                structured_salary=item.get("structured_salary"),
                structured_workplace=item.get("workplace"),
                structured_employment_type=item.get("employment_type"),
                structured_org=item.get("structured_org"),
                structured_published=item.get("published_at"),
                enrich_live=False,
            )
            if rec.get("closed") or rec.get("is_hub"):
                continue
            valid, rel_score, _ = evaluate_job_relevance(
                title=rec["title"],
                description=rec["description"],
                url=rec["url"],
                location=rec["location"],
                domain=rec["domain"],
                employment_type=rec["employment_type"],
                eligibility=rec["eligibility"],
                source_tier=rec["source_tier"],
                published_at=rec.get("published_at"),
                deadline_at=rec.get("deadline_at"),
            )
            if not valid:
                continue
            rec["relevance_score"] = rel_score
            _, j_new, _ = _persist_extracted_job(db, rec, item.get("source_name") or "Company ATS")
            count += int(j_new)
    return count


def verify_job(db: Session, job: Job) -> dict[str, Any]:
    """Verify live status AND re-enrich compensation/skills/location/work_mode from the live listing."""
    url = job.application_url
    if not url:
        return {"status": "uncertain", "evidence": "No application URL available."}
    try:
        # Try structured ATS endpoint first when applicable
        ats_detail = fetch_ats_job_detail(url)
        if ats_detail:
            rec = extract_full_job_record(
                url=ats_detail["url"],
                raw_title=ats_detail["title"] or job.title,
                raw_content=ats_detail["content"],
                raw_location=ats_detail["location"],
                structured_salary=ats_detail.get("structured_salary"),
                structured_workplace=ats_detail.get("workplace"),
                structured_employment_type=ats_detail.get("employment_type"),
                structured_published=ats_detail.get("published_at"),
                enrich_live=False,
            )
            _apply_re_extraction_to_job(job, rec, db=db)
            job.hiring_status = "active"
            job.last_verified_at = datetime.now(timezone.utc)
            evidence = "Verified active directly via employer ATS API and refreshed job fields."
            db.add(JobVerification(job_id=job.id, status="active", http_status=200, evidence=evidence, checked_url=url))
            return {"status": "active", "evidence": evidence}

        page = fetch_page_enrichment(url, timeout=15.0)
        if page.get("skipped"):
            return {"status": job.hiring_status or "uncertain", "evidence": "Third-party job board blocks automated HTTP verification; open link to verify."}
        if not page.get("fetched"):
            evidence = f"Verification request failed: {page.get('error', 'unreachable')}"
            db.add(JobVerification(job_id=job.id, status="uncertain", evidence=evidence, checked_url=url))
            return {"status": "uncertain", "evidence": evidence}

        http_status = page.get("http_status")
        final_url = page.get("final_url") or url
        if page.get("closed"):
            status, evidence = "closed", "Listing returned 404/410 or contains an explicit closed/expired vacancy signal."
        else:
            body_low = (page.get("body_text") or "").lower()
            ld_title = (page.get("ld_title") or "").lower()
            title_tokens = [w for w in re.split(r"[^a-z0-9]+", job.title.lower()) if len(w) >= 3]
            token_hits = sum(1 for w in title_tokens if w in body_low or w in ld_title)
            if http_status == 200 and (page.get("ld_title") or (title_tokens and token_hits / len(title_tokens) >= 0.65)):
                status, evidence = "active", "Fetched live posting contains structured job metadata / vacancy title."
                rec = extract_full_job_record(
                    url=final_url,
                    raw_title=page.get("ld_title") or job.title,
                    raw_content=page.get("ld_description") or page.get("body_text") or job.description or "",
                    raw_location=page.get("ld_location") or job.location,
                    structured_salary=page.get("ld_salary"),
                    structured_workplace=page.get("ld_workplace"),
                    structured_employment_type=page.get("ld_employment_type"),
                    structured_published=page.get("ld_date_posted"),
                    structured_deadline=page.get("ld_valid_through"),
                    enrich_live=False,
                )
                _apply_re_extraction_to_job(job, rec, db=db)
            else:
                status, evidence = "uncertain", f"HTTP {http_status}; page did not contain clear job-specific text."

        job.hiring_status = status
        job.last_verified_at = datetime.now(timezone.utc)
        db.add(JobVerification(job_id=job.id, status=status, http_status=http_status, evidence=evidence, checked_url=final_url))
        return {"status": status, "evidence": evidence}
    except Exception as exc:
        evidence = f"Verification request failed: {str(exc)[:250]}"
        db.add(JobVerification(job_id=job.id, status="uncertain", evidence=evidence, checked_url=url))
        return {"status": "uncertain", "evidence": evidence}


def _apply_re_extraction_to_job(job: Job, rec: dict[str, Any], db: Session | None = None) -> bool:
    changed = False
    session = db or object_session(job)
    if rec.get("description") and len(rec["description"]) > len(job.description or ""):
        job.description = rec["description"]
        changed = True
    new_loc = str(rec.get("location") or "").strip()[:255]
    if job.location in (None, "", "Not specified") and new_loc and new_loc != "Not specified":
        if session is None or not _has_job_location_conflict(session, job, new_loc):
            job.location = new_loc
            changed = True
    for attr in ("work_mode", "experience_level", "duration", "source_tier", "published_at", "deadline_at"):
        if getattr(job, attr) is None and rec.get(attr) is not None:
            setattr(job, attr, rec[attr])
            changed = True
    if rec.get("domain") and (not job.domain or job.domain == "Software / Technology"):
        job.domain = rec["domain"]
        changed = True
    if rec.get("required_skills") and len(rec["required_skills"]) > len(job.required_skills or []):
        job.required_skills = rec["required_skills"]
        changed = True
    if rec.get("eligibility") and len(rec["eligibility"]) > len(job.eligibility or {}):
        job.eligibility = rec["eligibility"]
        changed = True
    if rec.get("ppo_status") in {"confirmed", "indicated"} and job.ppo_status == "unknown":
        job.ppo_status = rec["ppo_status"]
        changed = True
    int_caps = {"stipend_min": 1_000_000, "stipend_max": 1_000_000, "ctc_min": 50_000_000, "ctc_max": 50_000_000}
    for key in (
        "stipend_min", "stipend_max", "currency", "stipend_period", "stipend_evidence",
        "ctc_min", "ctc_max", "ctc_currency", "ctc_evidence", "compensation_type",
    ):
        val = _safe_pg_int(rec.get(key), int_caps[key]) if key in int_caps else rec.get(key)
        if getattr(job, key) is None and val is not None:
            setattr(job, key, val)
            changed = True
    if rec.get("stipend_status") and rec["stipend_status"] != "undisclosed" and job.stipend_status in (None, "undisclosed"):
        job.stipend_status = rec["stipend_status"]
        changed = True
    return changed


def re_extract_jobs(db: Session, fetch_live: bool = False, limit: int = 300) -> int:
    """Re-run compensation & field extraction across existing jobs in the database."""
    jobs = list(db.scalars(select(Job).order_by(Job.created_at.desc()).limit(limit)).all())
    updated = 0
    for job in jobs:
        rec = extract_full_job_record(
            url=job.application_url or "https://company.com",
            raw_title=job.title or "",
            raw_content=job.description or "",
            raw_location=job.location,
            enrich_live=fetch_live and bool(job.application_url) and len(job.description or "") < 1200,
        )
        if rec.get("closed"):
            job.hiring_status = "closed"
            updated += 1
            continue
        if rec.get("is_hub"):
            continue
        if _apply_re_extraction_to_job(job, rec, db=db):
            updated += 1
    db.commit()
    return updated
