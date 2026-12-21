from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, select, text

from app import models  # noqa: F401 - register model metadata
from app.api.routes import router
from app.core.config import settings
from app.db.base import Base
from app.db.session import SessionLocal, engine
from app.models import Job
from app.services.discovery import _safe_pg_int, _stipend_details, cleanup_stale_jobs
from app.services.extractor import (
    classify_source_tier,
    extract_duration,
    extract_eligibility,
    extract_location,
    extract_skills,
    infer_domain,
    infer_employment_type,
    infer_experience_level,
    infer_work_mode,
    match_company_in_registry,
    ppo_status,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Convenient for local development. Use Alembic migrations before production.
    Base.metadata.create_all(bind=engine)
    existing_job_columns = {column["name"] for column in inspect(engine).get_columns("jobs")}
    additions = {
        "stipend_status": "VARCHAR(30) NOT NULL DEFAULT 'undisclosed'",
        "stipend_period": "VARCHAR(30)",
        "stipend_evidence": "TEXT",
        "ctc_min": "INTEGER",
        "ctc_max": "INTEGER",
        "ctc_currency": "VARCHAR(10)",
        "ctc_evidence": "TEXT",
        "compensation_type": "VARCHAR(30)",
        "source_tier": "VARCHAR(30)",
        "relevance_score": "FLOAT",
        "duration": "VARCHAR(80)",
    }
    with engine.begin() as connection:
        for column, sql_type in additions.items():
            if column not in existing_job_columns:
                connection.execute(text(f"ALTER TABLE jobs ADD COLUMN {column} {sql_type}"))

    # Backfill compensation (stipend + CTC) and missing structured fields for existing jobs.
    with SessionLocal() as db:
        for job in db.query(Job).yield_per(200):
            desc = job.description or ""
            title = job.title or ""
            if desc and (job.stipend_status in (None, "undisclosed") or job.ctc_min is None):
                extracted = _stipend_details(desc, title)
                if extracted["stipend_status"] in ("paid", "unpaid", "unclear"):
                    if job.stipend_status in (None, "undisclosed"):
                        job.stipend_status = extracted["stipend_status"]
                    int_caps = {"stipend_min": 1_000_000, "stipend_max": 1_000_000, "ctc_min": 50_000_000, "ctc_max": 50_000_000}
                    for key in (
                        "stipend_min", "stipend_max", "currency", "stipend_period", "stipend_evidence",
                        "ctc_min", "ctc_max", "ctc_currency", "ctc_evidence", "compensation_type",
                    ):
                        val = _safe_pg_int(extracted.get(key), int_caps[key]) if key in int_caps else extracted.get(key)
                        if getattr(job, key) is None and val is not None:
                            setattr(job, key, val)
            if job.source_tier is None and job.application_url:
                reg = match_company_in_registry(job.application_url, title, desc)
                cname = job.company.name if job.company else None
                job.source_tier = classify_source_tier(job.application_url, reg, company_name=cname)
            if desc:
                if job.work_mode is None:
                    job.work_mode = infer_work_mode(job.location, title, desc)
                if not job.required_skills:
                    job.required_skills = extract_skills(desc, title)
                if not job.domain or job.domain == "Software / Technology":
                    job.domain = infer_domain(title, desc, job.required_skills)
                if not job.eligibility:
                    job.eligibility = extract_eligibility(title, desc, job.employment_type)
                if job.experience_level is None:
                    job.experience_level = infer_experience_level(title, desc, job.employment_type, job.eligibility or {})
                if job.duration is None:
                    job.duration = extract_duration(desc)
                if job.ppo_status in ("unknown", "indicated"):
                    recomputed_ppo = ppo_status(desc, title)
                    if job.ppo_status == "unknown":
                        job.ppo_status = recomputed_ppo
                    elif recomputed_ppo != "indicated":
                        job.ppo_status = recomputed_ppo
                if job.location in (None, "Not specified"):
                    loc, _ = extract_location(job.location, title, desc)
                    if loc != "Not specified":
                        conflict = db.scalar(
                            select(Job).where(
                                Job.company_id == job.company_id,
                                Job.normalized_title == job.normalized_title,
                                Job.location == loc,
                                Job.id != job.id,
                            )
                        )
                        if not conflict:
                            job.location = loc
            if (job.country or "").strip().lower() in ("in", "ind", "bharat"):
                job.country = "India"
        db.commit()
        cleanup_stale_jobs(db)
    yield


app = FastAPI(title=settings.app_name, version="0.6.0", debug=settings.debug, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router, prefix=settings.api_prefix)


@app.get("/")
def root():
    return {"name": settings.app_name, "version": "0.6.0", "docs": "/docs", "api": settings.api_prefix}
