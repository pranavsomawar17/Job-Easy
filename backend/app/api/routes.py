from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, BackgroundTasks
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session
from sqlalchemy import select, or_
from app.db.session import SessionLocal, get_db
from app.models import CandidateProfile, CandidateSkill, Company, CompanySource, CompanyFolder, CompanyPipeline, Job, AgentRun, JobMatch, ApplicationTracker
from app.schemas.common import (CandidateProfileCreate, CandidateProfileRead, CompanyCreate, CompanyRead, JobRead, AgentRunRead, SkillCreate, SkillRead, DiscoveryRequest, DiscoveryResponse, CompanyFolderCreate, CompanyFolderRead, CompanyPipelineUpdate, ApplicationCreate, ApplicationUpdate, ApplicationRead)
from app.services.discovery import cleanup_stale_jobs, run_discovery, extract_ats_jobs, verify_job, re_extract_jobs
from app.services.export import build_smart_export
from app.services.matching import match_all

router = APIRouter()


def _canonical_filter(value: str | None) -> str | None:
    if value is None:
        return None
    raw = " ".join(value.lower().replace("/", " ").replace("-", " ").replace("&", " ").split())
    aliases = {
        "in": "india", "ind": "india", "bharat": "india",
        "usa": "united states", "us": "united states", "uk": "united kingdom", "gb": "united kingdom",
        "ai ml": "artificial intelligence machine learning", "artificial intelligence": "artificial intelligence machine learning",
        "onsite": "on site", "work from home": "remote", "wfh": "remote",
        "not disclosed": "undisclosed", "not mentioned": "undisclosed",
        "fresher": "graduate", "new grad": "graduate", "entry level": "graduate", "intern": "internship", "full time": "full_time",
    }
    return aliases.get(raw, raw)


def _country_filter_values(value: str) -> set[str]:
    canonical = _canonical_filter(value)
    if canonical == "india": return {"india", "in", "ind", "bharat"}
    if canonical == "united states": return {"united states", "united states of america", "usa", "us"}
    if canonical == "united kingdom": return {"united kingdom", "uk", "gb", "gbr"}
    return {canonical or value.lower()}

@router.get("/health")
def health(): return {"status": "ok", "service": "hirehunt-api"}

def _profile(db: Session):
    profile = db.scalar(select(CandidateProfile).order_by(CandidateProfile.id))
    if not profile: raise HTTPException(status_code=404, detail="Create your candidate profile first")
    return profile

@router.get("/profile", response_model=CandidateProfileRead)
def get_profile(db: Session = Depends(get_db)):
    return _profile(db)

@router.post("/profile", response_model=CandidateProfileRead)
def create_or_update_profile(payload: CandidateProfileCreate, db: Session = Depends(get_db)):
    profile = db.scalar(select(CandidateProfile).order_by(CandidateProfile.id))
    if profile is None:
        profile = CandidateProfile(**payload.model_dump()); db.add(profile)
    else:
        for key, value in payload.model_dump().items(): setattr(profile, key, value)
    db.commit(); db.refresh(profile); return profile

@router.get("/profile/skills", response_model=list[SkillRead])
def list_skills(db: Session = Depends(get_db)):
    profile = _profile(db)
    return list(db.scalars(select(CandidateSkill).where(CandidateSkill.candidate_id == profile.id).order_by(CandidateSkill.name)).all())

@router.post("/profile/skills", response_model=SkillRead)
def add_skill(payload: SkillCreate, db: Session = Depends(get_db)):
    profile = _profile(db)
    existing = db.scalar(select(CandidateSkill).where(CandidateSkill.candidate_id == profile.id, CandidateSkill.name.ilike(payload.name.strip())))
    if existing:
        existing.proficiency = payload.proficiency
        db.commit(); db.refresh(existing); return existing
    skill = CandidateSkill(candidate_id=profile.id, name=payload.name.strip(), proficiency=payload.proficiency)
    db.add(skill); db.commit(); db.refresh(skill); return skill

@router.delete("/profile/skills/{skill_id}")
def delete_skill(skill_id: int, db: Session = Depends(get_db)):
    profile = _profile(db)
    skill = db.get(CandidateSkill, skill_id)
    if not skill or skill.candidate_id != profile.id: raise HTTPException(404, "Skill not found")
    db.delete(skill); db.commit(); return {"deleted": True}

@router.post("/profile/resume")
async def upload_resume(file: UploadFile = File(...), db: Session = Depends(get_db)):
    profile = _profile(db)
    filename = (file.filename or "resume").lower()
    data = await file.read()
    if len(data) > 8 * 1024 * 1024: raise HTTPException(413, "Resume must be 8 MB or smaller")
    text = ""
    try:
        if filename.endswith(".pdf"):
            import fitz
            doc = fitz.open(stream=data, filetype="pdf"); text = "\n".join(page.get_text() for page in doc)
        elif filename.endswith(".docx"):
            from docx import Document
            import io
            doc = Document(io.BytesIO(data)); text = "\n".join(p.text for p in doc.paragraphs)
        elif filename.endswith(".txt"):
            text = data.decode("utf-8", errors="replace")
        else: raise HTTPException(400, "Supported formats: PDF, DOCX and TXT")
    except HTTPException: raise
    except Exception as exc: raise HTTPException(400, f"Could not extract resume text: {exc}")
    profile.resume_text = text[:100000]; profile.resume_filename = file.filename
    db.commit()
    return {"filename": file.filename, "characters_extracted": len(text), "message": "Resume text saved. Review your skills and profile details."}

def _company_payload(db: Session, company: Company):
    pipeline = db.scalar(select(CompanyPipeline).where(CompanyPipeline.company_id == company.id))
    folder = db.get(CompanyFolder, pipeline.folder_id) if pipeline and pipeline.folder_id else None
    return {
        "id": company.id, "name": company.name, "website": company.website,
        "careers_url": company.careers_url, "industry": company.industry,
        "headquarters": company.headquarters, "is_watched": company.is_watched,
        "folder_id": pipeline.folder_id if pipeline else None,
        "folder_name": folder.name if folder else None,
        "pipeline_status": pipeline.status if pipeline else "discovered",
        "notes": pipeline.notes if pipeline else None,
    }

@router.get("/company-folders", response_model=list[CompanyFolderRead])
def list_company_folders(db: Session = Depends(get_db)):
    return list(db.scalars(select(CompanyFolder).order_by(CompanyFolder.name)).all())

@router.post("/company-folders", response_model=CompanyFolderRead)
def create_company_folder(payload: CompanyFolderCreate, db: Session = Depends(get_db)):
    name = payload.name.strip()
    if not name: raise HTTPException(400, "Folder name cannot be empty")
    existing = db.scalar(select(CompanyFolder).where(CompanyFolder.name.ilike(name)))
    if existing: raise HTTPException(409, "A folder with that name already exists")
    folder = CompanyFolder(name=name); db.add(folder); db.commit(); db.refresh(folder); return folder

@router.get("/companies", response_model=list[CompanyRead])
def list_companies(watched: bool | None = None, folder_id: int | None = None, pipeline_status: str | None = None, q: str | None = None, limit: int = Query(default=200, ge=1, le=500), db: Session = Depends(get_db)):
    stmt = select(Company).order_by(Company.updated_at.desc()).limit(limit)
    if watched is not None: stmt = stmt.where(Company.is_watched == watched)
    if q: stmt = stmt.where(Company.name.ilike(f"%{q}%"))
    companies = list(db.scalars(stmt).all())
    output = [_company_payload(db, c) for c in companies]
    if folder_id is not None: output = [c for c in output if c["folder_id"] == folder_id]
    if pipeline_status: output = [c for c in output if c["pipeline_status"] == pipeline_status]
    return output

def _is_safe_http_url(url: str) -> bool:
    parsed = urlparse(url.strip())
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)


@router.post("/companies", response_model=CompanyRead)
def create_company(payload: CompanyCreate, db: Session = Depends(get_db)):
    name = payload.name.strip()
    if not name:
        raise HTTPException(400, "Company name cannot be empty")
    if payload.website and not _is_safe_http_url(payload.website):
        raise HTTPException(400, "Website URL must start with http:// or https://")
    if payload.careers_url and not _is_safe_http_url(payload.careers_url):
        raise HTTPException(400, "Careers URL must start with http:// or https://")
    existing = db.scalar(select(Company).where(Company.name.ilike(name)))
    if existing: raise HTTPException(409, "Company already exists")
    company = Company(**{**payload.model_dump(), "name": name}, is_watched=True)
    db.add(company); db.flush()
    db.add(CompanyPipeline(company_id=company.id, status="shortlisted", updated_manually=True))
    db.commit(); db.refresh(company); return _company_payload(db, company)

@router.patch("/companies/{company_id}/pipeline", response_model=CompanyRead)
def update_company_pipeline(company_id: int, payload: CompanyPipelineUpdate, db: Session = Depends(get_db)):
    company = db.get(Company, company_id)
    if not company: raise HTTPException(404, "Company not found")
    if payload.folder_id is not None and not db.get(CompanyFolder, payload.folder_id):
        raise HTTPException(404, "Company folder not found")
    pipeline = db.scalar(select(CompanyPipeline).where(CompanyPipeline.company_id == company_id))
    if not pipeline:
        pipeline = CompanyPipeline(company_id=company_id); db.add(pipeline)
    pipeline.folder_id = payload.folder_id
    pipeline.status = payload.status
    pipeline.notes = payload.notes
    pipeline.updated_manually = True
    company.is_watched = True
    db.commit(); db.refresh(company)
    return _company_payload(db, company)

@router.post("/companies/{company_id}/watch", response_model=CompanyRead)
def watch_company(company_id: int, db: Session = Depends(get_db)):
    company = db.get(Company, company_id)
    if not company: raise HTTPException(404, "Company not found")
    company.is_watched = not company.is_watched
    db.commit(); db.refresh(company); return _company_payload(db, company)

@router.delete("/companies/{company_id}/watch")
def unwatch_company(company_id: int, db: Session = Depends(get_db)):
    company = db.get(Company, company_id)
    if not company: raise HTTPException(404, "Company not found")
    company.is_watched = False; db.commit(); return {"is_watched": False}

@router.get("/jobs", response_model=list[JobRead])
def list_jobs(
    status: str | None = None, domain: str | None = None, location: str | None = None, country: str | None = None,
    q: str | None = None, work_mode: str | None = None, employment_type: str | None = None,
    ppo_status: str | None = None, stipend_status: str | None = None, source_tier: str | None = None,
    min_match_score: float | None = Query(default=None, ge=0, le=100),
    min_stipend: int | None = Query(default=None, ge=0), max_stipend: int | None = Query(default=None, ge=0),
    min_ctc: int | None = Query(default=None, ge=0),
    verified_only: bool = False, include_closed: bool = False,
    sort: str = Query(default="recent", pattern="^(recent|match|stipend|ctc|relevance)$"),
    limit: int = Query(default=200, ge=1, le=500), db: Session = Depends(get_db)
):
    stmt = select(Job, Company.name, JobMatch.score, JobMatch.explanation).join(Company, Company.id == Job.company_id).outerjoin(JobMatch, JobMatch.job_id == Job.id)
    if status:
        stmt = stmt.where(Job.hiring_status == _canonical_filter(status))
    elif not include_closed:
        stmt = stmt.where(Job.hiring_status != "closed")
    if domain:
        canonical_domain = _canonical_filter(domain)
        if canonical_domain == "artificial intelligence machine learning":
            stmt = stmt.where(or_(Job.domain.ilike("%AI%"), Job.domain.ilike("%machine learning%"), Job.title.ilike("%AI%"), Job.title.ilike("%machine learning%"), Job.description.ilike("%machine learning%")))
        else:
            stmt = stmt.where(or_(Job.domain.ilike(f"%{domain}%"), Job.title.ilike(f"%{domain}%"), Job.description.ilike(f"%{domain}%")))
    if location:
        canonical_location = _canonical_filter(location)
        if canonical_location == "india":
            stmt = stmt.where(or_(Job.country.ilike("%india%"), Job.country.ilike("%ind%"), Job.location.ilike("%india%"), Job.location.ilike("%pune%"), Job.location.ilike("%mumbai%"), Job.location.ilike("%bengaluru%"), Job.location.ilike("%bangalore%"), Job.location.ilike("%hyderabad%"), Job.location.ilike("%delhi%"), Job.location.ilike("%noida%"), Job.location.ilike("%chennai%")))
        else:
            stmt = stmt.where(Job.location.ilike(f"%{location}%"))
    if country:
        country_values = _country_filter_values(country)
        country_conditions = [Job.country.ilike(f"%{value}%") for value in country_values]
        if _canonical_filter(country) == "india":
            country_conditions.extend([Job.location.ilike(f"%{city}%") for city in ("India", "Pune", "Mumbai", "Bengaluru", "Bangalore", "Hyderabad", "Delhi", "Noida", "Chennai", "Kolkata")])
        stmt = stmt.where(or_(*country_conditions))
    if q: stmt = stmt.where(or_(Job.title.ilike(f"%{q}%"), Company.name.ilike(f"%{q}%"), Job.description.ilike(f"%{q}%")))
    if work_mode:
        mode = _canonical_filter(work_mode)
        if mode == "on site": stmt = stmt.where(or_(Job.work_mode.ilike("%onsite%"), Job.work_mode.ilike("%on-site%"), Job.work_mode.ilike("%on site%")))
        else: stmt = stmt.where(Job.work_mode.ilike(f"%{mode}%"))
    if employment_type:
        kind = _canonical_filter(employment_type)
        stmt = stmt.where(or_(Job.employment_type.ilike(f"%{kind}%"), Job.title.ilike(f"%{employment_type}%")))
    if ppo_status: stmt = stmt.where(Job.ppo_status.ilike(_canonical_filter(ppo_status)))
    if stipend_status: stmt = stmt.where(Job.stipend_status.ilike(_canonical_filter(stipend_status)))
    if source_tier:
        if source_tier == "official_only":
            stmt = stmt.where(Job.source_tier.in_(["official_company", "company_ats"]))
        else:
            stmt = stmt.where(Job.source_tier == source_tier)
    if min_match_score is not None: stmt = stmt.where(JobMatch.score >= min_match_score)
    if min_stipend is not None: stmt = stmt.where(Job.stipend_max >= min_stipend, Job.currency == "INR")
    if max_stipend is not None: stmt = stmt.where(Job.stipend_min <= max_stipend)
    if min_ctc is not None: stmt = stmt.where(Job.ctc_max >= min_ctc, Job.ctc_currency == "INR")
    if verified_only: stmt = stmt.where(Job.last_verified_at.is_not(None), Job.hiring_status == "active")
    if sort == "match": stmt = stmt.order_by(JobMatch.score.desc().nullslast(), Job.relevance_score.desc().nullslast(), Job.created_at.desc())
    elif sort == "stipend": stmt = stmt.order_by(Job.stipend_max.desc().nullslast(), Job.ctc_max.desc().nullslast(), Job.created_at.desc())
    elif sort == "ctc": stmt = stmt.order_by(Job.ctc_max.desc().nullslast(), Job.stipend_max.desc().nullslast(), Job.created_at.desc())
    elif sort == "relevance": stmt = stmt.order_by(Job.relevance_score.desc().nullslast(), Job.created_at.desc())
    else: stmt = stmt.order_by(Job.created_at.desc())
    rows = db.execute(stmt.limit(limit)).all()
    output = []
    for row in rows:
        job = row[0]
        sources = sorted(job.sources, key=lambda source: (0 if source.source_name == "Official company careers" else 1 if "ATS" in source.source_name or source.source_name in ("Company / ATS career page", "Greenhouse", "Lever") else 2))
        output.append({**{c.name: getattr(job, c.name) for c in Job.__table__.columns}, "company_name": row[1], "match_score": row[2], "match_explanation": row[3], "source_name": sources[0].source_name if sources else None})
    return output

@router.post("/companies/{company_id}/extract")
def extract_company_jobs(company_id: int, db: Session = Depends(get_db)):
    company = db.get(Company, company_id)
    if not company: raise HTTPException(404, "Company not found")
    count = extract_ats_jobs(db, company); db.commit()
    return {"company_id": company_id, "new_jobs": count, "message": "Public ATS feeds checked where a supported board URL was found."}

@router.post("/jobs/{job_id}/verify")
def verify_single_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job: raise HTTPException(404, "Job not found")
    result = verify_job(db, job); db.commit(); return result

@router.post("/jobs/verify-all")
def verify_all_jobs(limit: int = Query(default=30, ge=1, le=100), db: Session = Depends(get_db)):
    jobs = db.scalars(select(Job).where(Job.hiring_status != "closed").order_by(Job.created_at.desc()).limit(limit)).all()
    results = [{"job_id": job.id, **verify_job(db, job)} for job in jobs]
    db.commit(); return {"checked": len(results), "results": results}


@router.post("/jobs/re-extract")
def re_extract_existing_jobs(fetch_live: bool = False, limit: int = Query(default=300, ge=1, le=1000), db: Session = Depends(get_db)):
    updated = re_extract_jobs(db, fetch_live=fetch_live, limit=limit)
    return {"updated": updated, "message": f"Re-extracted structured fields and compensation for {updated} job(s)."}


@router.post("/jobs/cleanup")
def cleanup_old_jobs(
    max_age_days: int = Query(default=45, ge=7, le=180),
    unverified_age_days: int = Query(default=21, ge=3, le=90),
    db: Session = Depends(get_db),
):
    return cleanup_stale_jobs(db, max_age_days=max_age_days, unverified_age_days=unverified_age_days)


@router.get("/jobs/export")
def export_jobs_txt(
    preferred_locations: str | None = None,
    min_stipend: int = Query(default=15000, ge=0),
    min_ctc: int | None = Query(default=None, ge=0),
    strict_location: bool = True,
    include_remote: bool = True,
    include_undisclosed: bool = False,
    official_only: bool = False,
    employment_type: str | None = None,
    work_mode: str | None = None,
    q: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    locs_list = (
        [item.strip() for item in preferred_locations.split(",") if item.strip()]
        if preferred_locations is not None
        else None
    )
    txt, selected = build_smart_export(
        db,
        preferred_locations=locs_list,
        min_stipend=min_stipend,
        min_ctc=min_ctc,
        strict_location=strict_location,
        include_remote=include_remote,
        include_undisclosed=include_undisclosed,
        official_only=official_only,
        employment_type=employment_type,
        work_mode=work_mode,
        query=q,
        limit=limit,
    )
    return PlainTextResponse(
        content=txt,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="hirehunt-smart-export.txt"',
            "X-Export-Count": str(len(selected)),
        },
    )

@router.get("/applications", response_model=list[ApplicationRead])
def list_applications(db: Session = Depends(get_db)):
    rows = db.execute(
        select(ApplicationTracker, Job, Company.name)
        .outerjoin(Job, Job.id == ApplicationTracker.job_id)
        .outerjoin(Company, Company.id == Job.company_id)
        .order_by(ApplicationTracker.updated_at.desc())
    ).all()
    return [{
        "id": app.id, "job_id": app.job_id,
        "company_name": app.company_name or company_name or "Unknown company",
        "job_title": app.job_title or (job.title if job else "Role not specified"),
        "application_url": app.application_url or (job.application_url if job else None),
        "status": app.status, "applied_at": app.applied_at,
        "status_check_url": app.status_check_url, "notes": app.notes,
    } for app, job, company_name in rows]


@router.post("/applications", response_model=ApplicationRead)
def create_application(payload: ApplicationCreate, db: Session = Depends(get_db)):
    job = db.get(Job, payload.job_id) if payload.job_id is not None else None
    if payload.job_id is not None and not job:
        raise HTTPException(404, "Job not found")
    company_name = payload.company_name or (db.get(Company, job.company_id).name if job else None)
    job_title = payload.job_title or (job.title if job else None)
    if not company_name or not company_name.strip() or not job_title or not job_title.strip():
        raise HTTPException(400, "Company name and job title are required for a manual application")
    if payload.application_url and not payload.application_url.startswith(("http://", "https://")):
        raise HTTPException(400, "Application URL must start with http:// or https://")
    if payload.status_check_url and not payload.status_check_url.startswith(("http://", "https://")):
        raise HTTPException(400, "Status-check URL must start with http:// or https://")
    if payload.job_id is not None:
        existing = db.scalar(select(ApplicationTracker).where(ApplicationTracker.job_id == payload.job_id))
        if existing:
            raise HTTPException(409, "This job is already in your application tracker")
    tracker = ApplicationTracker(
        job_id=payload.job_id, company_name=company_name.strip(), job_title=job_title.strip(),
        application_url=payload.application_url or (job.application_url if job else None),
        status=payload.status, applied_at=payload.applied_at,
        status_check_url=payload.status_check_url, notes=payload.notes,
    )
    db.add(tracker)
    db.commit()
    db.refresh(tracker)
    return {"id": tracker.id, "job_id": tracker.job_id, "company_name": tracker.company_name,
            "job_title": tracker.job_title, "application_url": tracker.application_url,
            "status": tracker.status, "applied_at": tracker.applied_at,
            "status_check_url": tracker.status_check_url, "notes": tracker.notes}


@router.patch("/applications/{application_id}", response_model=ApplicationRead)
def update_application(application_id: int, payload: ApplicationUpdate, db: Session = Depends(get_db)):
    tracker = db.get(ApplicationTracker, application_id)
    if not tracker:
        raise HTTPException(404, "Application not found")
    if payload.status_check_url and not payload.status_check_url.startswith(("http://", "https://")):
        raise HTTPException(400, "Status-check URL must start with http:// or https://")
    for key, value in payload.model_dump().items():
        setattr(tracker, key, value)
    db.commit()
    db.refresh(tracker)
    job = db.get(Job, tracker.job_id) if tracker.job_id else None
    company = db.get(Company, job.company_id) if job else None
    return {"id": tracker.id, "job_id": tracker.job_id,
            "company_name": tracker.company_name or (company.name if company else "Unknown company"),
            "job_title": tracker.job_title or (job.title if job else "Role not specified"),
            "application_url": tracker.application_url or (job.application_url if job else None),
            "status": tracker.status, "applied_at": tracker.applied_at,
            "status_check_url": tracker.status_check_url, "notes": tracker.notes}


@router.post("/matching/run")
def run_matching(db: Session = Depends(get_db)):
    count = match_all(db)
    return {"jobs_scored": count, "message": "AI-assisted weighted matching completed."}

def _run_discovery_background(
    run_id: int,
    query: str | None,
    locations: list[str] | None,
    max_results: int,
    include_third_party: bool,
    max_third_party_ratio: float,
) -> None:
    db = SessionLocal()
    try:
        run_discovery(
            db=db,
            query=query,
            locations=locations,
            max_results=max_results,
            include_third_party=include_third_party,
            max_third_party_ratio=max_third_party_ratio,
            existing_run_id=run_id,
        )
    except Exception as exc:
        db.rollback()
        run = db.get(AgentRun, run_id)
        if run is not None:
            run.status = "failed"
            run.error_message = str(exc)[:1000]
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
    finally:
        db.close()


@router.post("/discovery/run", response_model=DiscoveryResponse)
def discovery_run(
    payload: DiscoveryRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    if not payload.async_run:
        return run_discovery(
            db=db,
            query=payload.query,
            locations=payload.locations,
            max_results=payload.max_results,
            include_third_party=payload.include_third_party,
            max_third_party_ratio=payload.max_third_party_ratio,
        )

    run = AgentRun(
        agent_name="company_first_discovery",
        status="queued",
        items_found=0,
        metadata_json={"query": payload.query, "async_run": True},
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    background_tasks.add_task(
        _run_discovery_background,
        run_id=run.id,
        query=payload.query,
        locations=payload.locations,
        max_results=payload.max_results,
        include_third_party=payload.include_third_party,
        max_third_party_ratio=payload.max_third_party_ratio,
    )
    return {
        "run_id": run.id,
        "status": "queued",
        "companies_found": 0,
        "jobs_found": 0,
        "message": f"Discovery run #{run.id} queued.",
    }

@router.get("/matches")
def get_matches(limit: int = Query(default=100, ge=1, le=500), db: Session = Depends(get_db)):
    profile = _profile(db)
    rows = db.execute(select(JobMatch, Job, Company.name).join(Job, Job.id == JobMatch.job_id).join(Company, Company.id == Job.company_id).where(JobMatch.candidate_id == profile.id).order_by(JobMatch.score.desc()).limit(limit)).all()
    return [{"job_id": m.job_id, "score": m.score, "breakdown": m.breakdown, "explanation": m.explanation, "job": {"id": j.id, "title": j.title, "company_name": name, "location": j.location, "employment_type": j.employment_type, "hiring_status": j.hiring_status, "application_url": j.application_url}} for m, j, name in rows]

@router.get("/agents/runs", response_model=list[AgentRunRead])
def list_agent_runs(limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)):
    return list(db.scalars(select(AgentRun).order_by(AgentRun.created_at.desc(), AgentRun.id.desc()).limit(limit)).all())
