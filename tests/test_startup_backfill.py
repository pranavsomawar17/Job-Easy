import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient
from app.db.base import Base
from app.db.session import engine, SessionLocal
from app.models import Company, Job
from app.main import app


def test_startup_backfills_compensation_for_existing_v4_jobs():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    suffix = uuid.uuid4().hex[:10]
    company = Company(name=f"Backfill {suffix}", website="https://example.org")
    db.add(company)
    db.flush()
    job = Job(
        company_id=company.id,
        title="Software Engineering Intern",
        normalized_title=f"software engineering intern {suffix}",
        description="Interns will receive a stipend of INR 18,000 per month.",
        location="Pune, India",
        country="India",
        employment_type="internship",
        hiring_status="uncertain",
        ppo_status="unknown",
        stipend_status="undisclosed",
    )
    db.add(job)
    db.commit()
    job_id = job.id
    db.close()

    with TestClient(app):
        db = SessionLocal()
        refreshed = db.get(Job, job_id)
        assert refreshed.stipend_status == "paid"
        assert refreshed.stipend_min == 18000
        assert refreshed.stipend_max == 18000
        assert refreshed.stipend_period == "monthly"
        db.close()


def test_startup_repairs_false_indicated_ppo_status():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        suffix = uuid.uuid4().hex[:10]
        company = Company(name=f"PPO Backfill {suffix}", website="https://example.org")
        db.add(company)
        db.flush()
        false_job = Job(
            company_id=company.id,
            title="Software Engineering Intern",
            normalized_title=f"software intern false ppo {suffix}",
            description="Great learning opportunity with team support and opposite shift option.",
            location="Bengaluru, India",
            country="India",
            employment_type="internship",
            hiring_status="active",
            ppo_status="indicated",
            stipend_status="undisclosed",
        )
        true_job = Job(
            company_id=company.id,
            title="Backend Engineering Intern",
            normalized_title=f"backend intern true ppo {suffix}",
            description="Selected interns receive a Pre-Placement Offer based on performance.",
            location="Pune, India",
            country="India",
            employment_type="internship",
            hiring_status="active",
            ppo_status="indicated",
            stipend_status="undisclosed",
        )
        db.add_all([false_job, true_job])
        db.commit()
        false_id = false_job.id
        true_id = true_job.id
    finally:
        db.close()

    with TestClient(app):
        db = SessionLocal()
        try:
            refreshed_false = db.get(Job, false_id)
            refreshed_true = db.get(Job, true_id)
            assert refreshed_false.ppo_status == "unknown"
            assert refreshed_true.ppo_status == "indicated"
        finally:
            db.close()
