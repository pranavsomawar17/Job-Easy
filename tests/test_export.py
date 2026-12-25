import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import CandidateProfile, Company, Job, JobMatch
from app.services.export import build_smart_export


def test_export_filters_good_stipend_valid_links_and_excludes_unpaid_closed():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)

    with Session(engine) as db:
        comp = Company(name="ExportTestCo", website="https://exporttest.in")
        db.add(comp)
        db.flush()

        good_intern = Job(
            company_id=comp.id,
            title="Backend Engineering Intern",
            normalized_title="backend engineering intern",
            description="Bengaluru, India.",
            location="Bengaluru, India",
            country="India",
            work_mode="hybrid",
            employment_type="internship",
            stipend_status="paid",
            stipend_min=35000,
            stipend_max=45000,
            currency="INR",
            stipend_period="monthly",
            source_tier="official_company",
            hiring_status="active",
            application_url="https://exporttest.in/jobs/backend-intern",
            required_skills=["Python", "FastAPI"],
        )
        weekly_intern = Job(
            company_id=comp.id,
            title="Python Data Intern",
            normalized_title="python data intern",
            description="Pune, India.",
            location="Pune, India",
            country="India",
            work_mode="onsite",
            employment_type="internship",
            stipend_status="paid",
            stipend_min=6000,
            stipend_max=6000,
            currency="INR",
            stipend_period="weekly",
            source_tier="company_ats",
            hiring_status="active",
            application_url="https://jobs.lever.co/exporttest/weekly-intern",
        )
        ctc_grad = Job(
            company_id=comp.id,
            title="Graduate Software Engineer",
            normalized_title="graduate software engineer",
            description="Pune, India.",
            location="Pune, India",
            country="India",
            employment_type="graduate",
            stipend_status="paid",
            ctc_min=1200000,
            ctc_max=1400000,
            ctc_currency="INR",
            source_tier="official_company",
            hiring_status="active",
            application_url="https://exporttest.in/jobs/grad-sde",
        )
        low_stipend = Job(
            company_id=comp.id,
            title="Low Pay Intern",
            normalized_title="low pay intern",
            description="Pune, India.",
            location="Pune, India",
            country="India",
            employment_type="internship",
            stipend_status="paid",
            stipend_min=5000,
            stipend_max=5000,
            currency="INR",
            stipend_period="monthly",
            source_tier="third_party",
            hiring_status="active",
            application_url="https://exporttest.in/jobs/low",
        )
        unpaid = Job(
            company_id=comp.id,
            title="Unpaid Intern",
            normalized_title="unpaid intern",
            description="Pune, India.",
            location="Pune, India",
            country="India",
            employment_type="internship",
            stipend_status="unpaid",
            hiring_status="active",
            application_url="https://exporttest.in/jobs/unpaid",
        )
        closed_good = Job(
            company_id=comp.id,
            title="Closed High Pay Intern",
            normalized_title="closed high pay intern",
            description="Pune, India.",
            location="Pune, India",
            country="India",
            employment_type="internship",
            stipend_status="paid",
            stipend_min=50000,
            stipend_max=50000,
            currency="INR",
            stipend_period="monthly",
            hiring_status="closed",
            application_url="https://exporttest.in/jobs/closed",
        )
        no_link = Job(
            company_id=comp.id,
            title="Missing Link Intern",
            normalized_title="missing link intern",
            description="Pune, India.",
            location="Pune, India",
            country="India",
            employment_type="internship",
            stipend_status="paid",
            stipend_min=40000,
            stipend_max=40000,
            currency="INR",
            stipend_period="monthly",
            hiring_status="active",
            application_url="javascript:alert(1)",
        )
        db.add_all([good_intern, weekly_intern, ctc_grad, low_stipend, unpaid, closed_good, no_link])
        db.commit()

        txt, selected = build_smart_export(
            db,
            preferred_locations=["Pune", "Bengaluru"],
            min_stipend=15000,
            strict_location=True,
        )
        titles = [item["job"].title for item in selected]
        assert "Backend Engineering Intern" in titles
        assert "Python Data Intern" in titles
        assert "Graduate Software Engineer" in titles
        assert "Low Pay Intern" not in titles
        assert "Unpaid Intern" not in titles
        assert "Closed High Pay Intern" not in titles
        assert "Missing Link Intern" not in titles
        assert "https://exporttest.in/jobs/backend-intern" in txt
        assert "https://jobs.lever.co/exporttest/weekly-intern" in txt
        assert "https://exporttest.in/jobs/grad-sde" in txt


def test_export_prefers_location_synonyms_and_strict_matching():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)

    with Session(engine) as db:
        profile = CandidateProfile(
            full_name="Test Candidate",
            preferred_locations=["Bangalore", "Pune"],
            preferred_domains=["Backend Development"],
            work_modes=["remote", "hybrid"],
        )
        comp = Company(name="LocCorp", website="https://loccorp.in")
        db.add_all([profile, comp])
        db.flush()

        blr_job = Job(
            company_id=comp.id,
            title="SDE Intern BLR",
            normalized_title="sde intern blr",
            description="Bengaluru, India.",
            location="Bengaluru, India",
            country="India",
            work_mode="hybrid",
            employment_type="internship",
            stipend_status="paid",
            stipend_min=45000,
            stipend_max=45000,
            currency="INR",
            stipend_period="monthly",
            source_tier="official_company",
            hiring_status="active",
            application_url="https://loccorp.in/jobs/blr",
        )
        remote_job = Job(
            company_id=comp.id,
            title="Remote Backend Intern",
            normalized_title="remote backend intern",
            description="Remote India.",
            location="Remote, India",
            country="India",
            work_mode="remote",
            employment_type="internship",
            stipend_status="paid",
            stipend_min=30000,
            stipend_max=30000,
            currency="INR",
            stipend_period="monthly",
            source_tier="company_ats",
            hiring_status="active",
            application_url="https://loccorp.in/jobs/remote",
        )
        chennai_job = Job(
            company_id=comp.id,
            title="Chennai Intern",
            normalized_title="chennai intern",
            description="Chennai, India.",
            location="Chennai, India",
            country="India",
            work_mode="onsite",
            employment_type="internship",
            stipend_status="paid",
            stipend_min=50000,
            stipend_max=50000,
            currency="INR",
            stipend_period="monthly",
            source_tier="official_company",
            hiring_status="active",
            application_url="https://loccorp.in/jobs/chennai",
        )
        db.add_all([blr_job, remote_job, chennai_job])
        db.flush()
        db.add(JobMatch(candidate_id=profile.id, job_id=blr_job.id, score=90.0, breakdown={}, explanation="Strong"))
        db.commit()

        _, strict_with_remote = build_smart_export(db, min_stipend=20000, strict_location=True, include_remote=True)
        strict_titles = [item["job"].title for item in strict_with_remote]
        assert strict_titles == ["SDE Intern BLR", "Remote Backend Intern"]

        _, strict_no_remote = build_smart_export(db, min_stipend=20000, strict_location=True, include_remote=False)
        assert [item["job"].title for item in strict_no_remote] == ["SDE Intern BLR"]

        _, boosted = build_smart_export(db, min_stipend=20000, strict_location=False, include_remote=True)
        assert [item["job"].title for item in boosted][0] == "SDE Intern BLR"
        assert "Chennai Intern" in [item["job"].title for item in boosted]


def test_export_api_route_returns_txt_attachment_and_headers():
    from app.db.session import SessionLocal
    from app.main import app

    with TestClient(app) as client:
        suffix = uuid.uuid4().hex[:8]
        db = SessionLocal()
        try:
            comp = Company(name=f"ExportApiCorp_{suffix}", website=f"https://exportapi-{suffix}.in")
            db.add(comp)
            db.flush()
            job = Job(
                company_id=comp.id,
                title=f"Smart Export Role {suffix}",
                normalized_title=f"smart export role {suffix}",
                description="Pune, India. Stipend INR 35,000/month.",
                location="Pune, India",
                country="India",
                work_mode="hybrid",
                employment_type="internship",
                stipend_status="paid",
                stipend_min=35000,
                stipend_max=35000,
                currency="INR",
                stipend_period="monthly",
                source_tier="official_company",
                hiring_status="active",
                application_url=f"https://exportapi-{suffix}.in/jobs/intern",
                required_skills=["Python", "FastAPI"],
            )
            db.add(job)
            db.commit()
        finally:
            db.close()

        resp = client.get(
            "/api/v1/jobs/export",
            params={
                "preferred_locations": "Pune, Bengaluru",
                "min_stipend": 25000,
                "strict_location": True,
                "q": suffix,
            },
        )
        assert resp.status_code == 200, resp.text
        assert "text/plain" in resp.headers.get("content-type", "")
        assert 'filename="hirehunt-smart-export.txt"' in resp.headers.get("content-disposition", "")
        assert resp.headers.get("x-export-count") == "1"
        assert f"Smart Export Role {suffix}" in resp.text
        assert f"https://exportapi-{suffix}.in/jobs/intern" in resp.text
        assert "INR 35,000/month" in resp.text
