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
