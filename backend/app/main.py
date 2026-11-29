from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.db.base import Base
from app.db.session import engine, SessionLocal
from sqlalchemy import inspect, text
from app import models  # noqa: F401 - register model metadata
from app.api.routes import router
from app.models import Job
from app.services.discovery import _stipend_details

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Convenient for the first local milestone. Use Alembic migrations before production.
    Base.metadata.create_all(bind=engine)
    # Additive migration for databases created by earlier HireHunt versions.
    existing_job_columns = {column["name"] for column in inspect(engine).get_columns("jobs")}
    additions = {
        "stipend_status": "VARCHAR(30) NOT NULL DEFAULT 'undisclosed'",
        "stipend_period": "VARCHAR(30)",
        "stipend_evidence": "TEXT",
    }
    with engine.begin() as connection:
        for column, sql_type in additions.items():
            if column not in existing_job_columns:
                connection.execute(text(f"ALTER TABLE jobs ADD COLUMN {column} {sql_type}"))
    # Backfill compensation data for jobs already collected by v4.
    with SessionLocal() as db:
        for job in db.query(Job).filter(Job.description.is_not(None)).yield_per(200):
            if job.stipend_status in (None, "undisclosed"):
                extracted = _stipend_details(job.description or "", job.title or "")
                if extracted["stipend_status"] in ("paid", "unpaid", "unclear"):
                    job.stipend_status = extracted["stipend_status"]
                    for key in ("stipend_min", "stipend_max", "currency", "stipend_period", "stipend_evidence"):
                        if getattr(job, key) is None and extracted.get(key) is not None:
                            setattr(job, key, extracted[key])
            if (job.country or "").strip().lower() in ("in", "ind", "bharat"):
                job.country = "India"
        db.commit()
    yield

app = FastAPI(title=settings.app_name, version="0.5.0", debug=settings.debug, lifespan=lifespan)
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
    return {"name": settings.app_name, "docs": "/docs", "api": settings.api_prefix}
