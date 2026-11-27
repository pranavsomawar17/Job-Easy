from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, BackgroundTasks
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.db.session import get_db
from app.models import CandidateProfile, CandidateSkill, Company, CompanySource, Job, AgentRun, JobMatch
from app.schemas.common import (CandidateProfileCreate, CandidateProfileRead, CompanyCreate, CompanyRead, JobRead, AgentRunRead, SkillCreate, SkillRead, DiscoveryRequest, DiscoveryResponse)
from app.services.discovery import run_discovery, extract_ats_jobs, verify_job
from app.services.matching import match_all

router = APIRouter()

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

@router.get("/companies", response_model=list[CompanyRead])
def list_companies(watched: bool | None = None, limit: int = Query(default=100, ge=1, le=500), db: Session = Depends(get_db)):
    stmt = select(Company).order_by(Company.updated_at.desc()).limit(limit)
    if watched is not None: stmt = stmt.where(Company.is_watched == watched)
    return list(db.scalars(stmt).all())

@router.post("/companies", response_model=CompanyRead)
def create_company(payload: CompanyCreate, db: Session = Depends(get_db)):
    existing = db.scalar(select(Company).where(Company.name.ilike(payload.name)))
    if existing: raise HTTPException(409, "Company already exists")
    company = Company(**payload.model_dump(), is_watched=True)
    db.add(company); db.commit(); db.refresh(company); return company

@router.post("/companies/{company_id}/watch", response_model=CompanyRead)
def watch_company(company_id: int, db: Session = Depends(get_db)):
    company = db.get(Company, company_id)
    if not company: raise HTTPException(404, "Company not found")
    company.is_watched = not company.is_watched; db.commit(); db.refresh(company); return company

@router.delete("/companies/{company_id}/watch")
def unwatch_company(company_id: int, db: Session = Depends(get_db)):
    company = db.get(Company, company_id)
    if not company: raise HTTPException(404, "Company not found")
    company.is_watched = False; db.commit(); return {"is_watched": False}

@router.get("/jobs", response_model=list[JobRead])
def list_jobs(status: str | None = None, domain: str | None = None, location: str | None = None, limit: int = Query(default=100, ge=1, le=500), db: Session = Depends(get_db)):
    stmt = select(Job, Company.name, JobMatch.score, JobMatch.explanation).join(Company, Company.id == Job.company_id).outerjoin(JobMatch, JobMatch.job_id == Job.id).order_by(Job.created_at.desc()).limit(limit)
    if status: stmt = stmt.where(Job.hiring_status == status)
    if domain: stmt = stmt.where(Job.domain.ilike(f"%{domain}%"))
    if location: stmt = stmt.where(Job.location.ilike(f"%{location}%"))
    rows = db.execute(stmt).all()
    return [{**{c.name: getattr(row[0], c.name) for c in Job.__table__.columns}, "company_name": row[1], "match_score": row[2], "match_explanation": row[3]} for row in rows]

@router.post("/discovery/run", response_model=DiscoveryResponse)
def start_discovery(payload: DiscoveryRequest, db: Session = Depends(get_db)):
    return run_discovery(db, payload.query, payload.locations, payload.max_results)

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

@router.post("/matching/run")
def run_matching(db: Session = Depends(get_db)):
    count = match_all(db)
    return {"jobs_scored": count, "message": "AI-assisted weighted matching completed."}

@router.get("/matches")
def get_matches(limit: int = Query(default=100, ge=1, le=500), db: Session = Depends(get_db)):
    profile = _profile(db)
    rows = db.execute(select(JobMatch, Job, Company.name).join(Job, Job.id == JobMatch.job_id).join(Company, Company.id == Job.company_id).where(JobMatch.candidate_id == profile.id).order_by(JobMatch.score.desc()).limit(limit)).all()
    return [{"job_id": m.job_id, "score": m.score, "breakdown": m.breakdown, "explanation": m.explanation, "job": {"id": j.id, "title": j.title, "company_name": name, "location": j.location, "employment_type": j.employment_type, "hiring_status": j.hiring_status, "application_url": j.application_url}} for m, j, name in rows]

@router.get("/agents/runs", response_model=list[AgentRunRead])
def list_agent_runs(limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db)):
    return list(db.scalars(select(AgentRun).order_by(AgentRun.created_at.desc()).limit(limit)).all())
