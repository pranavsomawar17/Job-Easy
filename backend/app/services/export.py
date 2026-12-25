"""Smart preference-driven plain-text (.txt) job export engine.

Ranks and filters open postings by compensation quality (monthly stipend and annual CTC),
candidate location preferences (including city synonyms and Remote India), match score,
and official/ATS source trust, ensuring every exported item has a valid job link.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CandidateProfile, Company, Job, JobMatch
from app.services.extractor import india_relevant
from app.services.matching import LOCATION_SYNONYMS, _loc_matches_term

_CURRENCY_TO_INR = {
    "INR": 1.0,
    "USD": 85.0,
    "EUR": 92.0,
    "GBP": 108.0,
}


def _is_valid_http_url(url: str | None) -> bool:
    raw = (url or "").strip()
    if not raw:
        return False
    try:
        parsed = urlparse(raw)
        return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


def _to_inr(amount: int, currency: str | None) -> int:
    rate = _CURRENCY_TO_INR.get((currency or "INR").upper(), 1.0)
    return int(round(amount * rate))


def _monthly_stipend_inr(job: Job) -> int | None:
    raw = job.stipend_max if job.stipend_max is not None else job.stipend_min
    if raw is None or raw <= 0:
        return None
    inr = _to_inr(int(raw), job.currency)
    period = (job.stipend_period or "monthly").lower()
    if period == "weekly":
        return inr * 4
    if period == "yearly":
        return max(1, inr // 12)
    return inr


def _annual_ctc_inr(job: Job) -> int | None:
    raw = job.ctc_max if job.ctc_max is not None else job.ctc_min
    if raw is None or raw <= 0:
        return None
    return _to_inr(int(raw), job.ctc_currency)


def _format_compensation_label(job: Job) -> str:
    parts: list[str] = []
    if job.stipend_status == "paid" and job.stipend_min is not None:
        cur = job.currency or "INR"
        period_map = {
            "one_time": "/total",
            "yearly": "/year",
            "weekly": "/week",
            "monthly": "/month",
        }
        suffix = period_map.get(job.stipend_period or "monthly", "/month")
        if job.stipend_max is not None and job.stipend_max != job.stipend_min:
            parts.append(f"{cur} {job.stipend_min:,}-{job.stipend_max:,}{suffix}")
        else:
            parts.append(f"{cur} {job.stipend_min:,}{suffix}")
    elif job.stipend_status == "paid" and job.ctc_min is None:
        parts.append("Paid (amount undisclosed)")

    if job.ctc_min is not None:
        cur = job.ctc_currency or "INR"
        if cur == "INR":
            c_min = f"INR {job.ctc_min / 100000:.1f}L".replace(".0L", "L")
            if job.ctc_max is not None and job.ctc_max != job.ctc_min:
                c_max = f"{job.ctc_max / 100000:.1f}L".replace(".0L", "L")
                parts.append(f"CTC {c_min}-{c_max}/yr")
            else:
                parts.append(f"CTC {c_min}/yr")
        else:
            if job.ctc_max is not None and job.ctc_max != job.ctc_min:
                parts.append(f"CTC {cur} {job.ctc_min:,}-{job.ctc_max:,}/yr")
            else:
                parts.append(f"CTC {cur} {job.ctc_min:,}/yr")

    if not parts:
        return (job.stipend_status or "undisclosed").replace("_", " ").title()
    return " | ".join(parts)


def evaluate_export_compensation(
    job: Job,
    min_stipend: int = 15000,
    min_ctc: int | None = None,
    include_undisclosed: bool = False,
) -> tuple[bool, float]:
    """Check whether a job meets compensation thresholds and return (passes, score_0_to_100)."""
    if (job.stipend_status or "").lower() == "unpaid":
        return False, 0.0

    monthly_inr = _monthly_stipend_inr(job)
    annual_ctc = _annual_ctc_inr(job)

    if monthly_inr is not None:
        if min_stipend > 0 and monthly_inr < min_stipend:
            ctc_floor = min_ctc if min_ctc is not None else max(min_stipend * 24, 360000)
            if annual_ctc is None or annual_ctc < ctc_floor:
                return False, 0.0
        if monthly_inr >= 50000:
            score = 100.0
        elif monthly_inr >= 35000:
            score = 92.0
        elif monthly_inr >= 25000:
            score = 84.0
        elif monthly_inr >= 15000:
            score = 74.0
        elif monthly_inr >= 10000:
            score = 60.0
        else:
            score = 45.0
        return True, score

    if annual_ctc is not None:
        ctc_floor = min_ctc if min_ctc is not None else (max(min_stipend * 24, 360000) if min_stipend > 0 else 0)
        if annual_ctc < ctc_floor:
            return False, 0.0
        if annual_ctc >= 1500000:
            score = 98.0
        elif annual_ctc >= 1000000:
            score = 90.0
        elif annual_ctc >= 600000:
            score = 78.0
        elif annual_ctc >= 400000:
            score = 66.0
        else:
            score = 52.0
        return True, score

    if not include_undisclosed and (min_stipend > 0 or (min_ctc is not None and min_ctc > 0)):
        return False, 0.0

    if job.stipend_status == "paid":
        return True, 42.0 if include_undisclosed or (min_stipend == 0 and not min_ctc) else 0.0
    if include_undisclosed:
        return True, 18.0
    return False, 0.0


def _location_synonyms_for(term: str) -> set[str]:
    low = term.strip().lower()
    if low in LOCATION_SYNONYMS:
        return LOCATION_SYNONYMS[low]
    for syns in LOCATION_SYNONYMS.values():
        if low in syns:
            return syns
    return {low}


def evaluate_export_location(
    job: Job,
    preferred_locations: list[str],
    strict_location: bool = True,
    include_remote: bool = True,
) -> tuple[bool, float, str]:
    """Match a job against preferred cities and Remote India, returning (passes, score, reason)."""
    cleaned_prefs = [p.strip() for p in preferred_locations if p and p.strip()]
    job_loc = (job.location or "").strip()
    job_loc_low = job_loc.lower()
    is_remote = (job.work_mode or "").lower() == "remote" or any(
        tok in job_loc_low for tok in ("remote", "work from home", "wfh")
    )

    if not cleaned_prefs:
        if is_remote:
            return True, 90.0, "Remote India"
        return True, 70.0, job_loc or "India"

    remote_tokens = {"remote", "remote india", "work from home", "wfh"}
    india_tokens = {"india", "pan india", "in", "ind"}
    city_prefs = [p for p in cleaned_prefs if p.lower() not in (remote_tokens | india_tokens)]
    wants_india_wide = any(p.lower() in india_tokens for p in cleaned_prefs)
    wants_remote = include_remote or any(p.lower() in remote_tokens for p in cleaned_prefs)

    for pref in city_prefs:
        syns = _location_synonyms_for(pref)
        if any(_loc_matches_term(s, job_loc_low, job.country) for s in syns):
            return True, 100.0, f"Matches preferred city ({pref})"

    if is_remote and wants_remote:
        return True, 90.0, "Remote India eligible"

    if wants_india_wide and india_relevant(job_loc, job.description or "", job.title or ""):
        if not city_prefs or job_loc_low in {"", "not specified", "india", "pan india"}:
            return True, 72.0, "India-wide match"
        if not strict_location:
            return True, 55.0, "India location (outside top cities)"

    if not strict_location:
        return True, 30.0, job_loc or "Location outside preference"

    return False, 0.0, "Outside preferred locations"


def _source_tier_label(job: Job) -> str:
    if job.source_tier == "official_company":
        return "Official Website"
    if job.source_tier == "company_ats":
        return "Company ATS"
    return "3rd Party"


def format_jobs_txt(
    entries: list[dict[str, Any]],
    *,
    profile_name: str | None,
    preferred_locations: list[str],
    min_stipend: int,
    min_ctc: int | None,
    strict_location: bool,
) -> str:
    """Render ranked smart-export entries into a clean plain-text file with direct opening links."""
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    locs_label = ", ".join(preferred_locations) if preferred_locations else "All India"
    ctc_label = f" | Min CTC: INR {min_ctc / 100000:.1f} LPA" if min_ctc else ""

    lines = [
        "================================================================================",
        "HIREHUNT AI - SMART JOB EXPORT (STIPEND & LOCATION PREFERENCE)",
        "================================================================================",
        f"Generated       : {now_str}",
        f"Candidate       : {profile_name or 'Default workspace'}",
        f"Preferred Locs  : {locs_label} ({'Strict match' if strict_location else 'Preference boosted'})",
        f"Min Stipend     : INR {min_stipend:,}/month{ctc_label}",
        f"Exported Roles  : {len(entries)}",
        "================================================================================",
        "",
    ]

    if not entries:
        lines.extend([
            "No open job listings matched the selected stipend, location, and link criteria.",
            "Tip: Try lowering the minimum stipend, enabling undisclosed/CTC roles, or disabling",
            "strict location matching to broaden results.",
            "",
        ])
        return "\n".join(lines)

    for idx, item in enumerate(entries, start=1):
        job: Job = item["job"]
        skills = ", ".join((job.required_skills or [])[:8]) or "Not specified"
        mode = job.work_mode or "Not specified"
        emp_type = (job.employment_type or "role").replace("_", " ").title()
        match_part = f"{item['match_score']:.0f}%" if item["match_score"] is not None else "N/A"
        lines.extend([
            f"[{idx}] {job.title} - {item['company_name']}",
            f"    Link         : {job.application_url}",
            f"    Compensation : {_format_compensation_label(job)} | PPO: {job.ppo_status}",
            f"    Location     : {job.location or 'Not specified'} | Mode: {mode} ({item['location_reason']})",
            f"    Source/Type  : {_source_tier_label(job)} | {emp_type} | Status: {job.hiring_status}",
            f"    Scores       : Smart Rank {item['export_score']:.1f}/100 | Profile Match {match_part}",
            f"    Skills       : {skills}",
            "",
        ])

    return "\n".join(lines)


def build_smart_export(
    db: Session,
    *,
    preferred_locations: list[str] | None = None,
    min_stipend: int = 15000,
    min_ctc: int | None = None,
    strict_location: bool = True,
    include_remote: bool = True,
    include_undisclosed: bool = False,
    official_only: bool = False,
    employment_type: str | None = None,
    work_mode: str | None = None,
    query: str | None = None,
    limit: int = 50,
) -> tuple[str, list[dict[str, Any]]]:
    """Filter, smart-rank, and format open job listings with links into a .txt export."""
    profile = db.scalar(select(CandidateProfile).order_by(CandidateProfile.id))
    effective_locs = (
        [x.strip() for x in preferred_locations if x and x.strip()]
        if preferred_locations is not None
        else list((profile.preferred_locations if profile else None) or [])
    )

    stmt = (
        select(Job, Company.name, JobMatch.score)
        .join(Company, Company.id == Job.company_id)
        .outerjoin(JobMatch, JobMatch.job_id == Job.id)
        .where(Job.hiring_status != "closed")
    )
    if official_only:
        stmt = stmt.where(Job.source_tier.in_(["official_company", "company_ats"]))
    if employment_type and employment_type != "all":
        stmt = stmt.where(Job.employment_type == employment_type)
    if work_mode:
        stmt = stmt.where(Job.work_mode.ilike(f"%{work_mode}%"))

    rows = db.execute(stmt).all()
    q_low = (query or "").strip().lower()

    ranked: list[dict[str, Any]] = []
    for job, company_name, match_score in rows:
        if not _is_valid_http_url(job.application_url):
            continue
        if not india_relevant(job.location, job.description or "", job.title or ""):
            continue
        if q_low and q_low not in f"{job.title} {company_name} {job.location or ''} {job.description or ''}".lower():
            continue

        comp_ok, comp_score = evaluate_export_compensation(
            job,
            min_stipend=min_stipend,
            min_ctc=min_ctc,
            include_undisclosed=include_undisclosed,
        )
        if not comp_ok:
            continue

        loc_ok, loc_score, loc_reason = evaluate_export_location(
            job,
            effective_locs,
            strict_location=strict_location,
            include_remote=include_remote,
        )
        if not loc_ok:
            continue

        fit_component = float(match_score if match_score is not None else (job.relevance_score or 50.0))
        trust_score = 100.0 if job.source_tier == "official_company" else (90.0 if job.source_tier == "company_ats" else 40.0)
        if job.hiring_status == "active":
            trust_score = min(100.0, trust_score + 10.0)

        export_score = round(
            comp_score * 0.35 + loc_score * 0.35 + fit_component * 0.20 + trust_score * 0.10,
            1,
        )
        ranked.append({
            "job": job,
            "company_name": company_name,
            "match_score": match_score,
            "comp_score": comp_score,
            "loc_score": loc_score,
            "location_reason": loc_reason,
            "export_score": export_score,
            "monthly_stipend_inr": _monthly_stipend_inr(job) or 0,
            "annual_ctc_inr": _annual_ctc_inr(job) or 0,
        })

    ranked.sort(
        key=lambda item: (
            item["export_score"],
            item["monthly_stipend_inr"],
            item["annual_ctc_inr"],
            item["match_score"] or 0.0,
        ),
        reverse=True,
    )
    selected = ranked[:limit]
    text = format_jobs_txt(
        selected,
        profile_name=profile.full_name if profile else None,
        preferred_locations=effective_locs,
        min_stipend=min_stipend,
        min_ctc=min_ctc,
        strict_location=strict_location,
    )
    return text, selected
