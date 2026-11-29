import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.services.discovery import _india_relevant, _stipend_details, _normalise_country


def test_country_aliases_normalise_to_india():
    assert _normalise_country("India") == "India"
    assert _normalise_country("IN") == "India"
    assert _normalise_country("IND") == "India"


def test_india_location_codes_are_accepted():
    assert _india_relevant("Bengaluru, IN", "Software Engineer")
    assert _india_relevant("Pune, IND", "Backend Intern")
    assert not _india_relevant("London, UK", "Software Engineer")


def test_monthly_stipend_amounts_are_extracted():
    result = _stipend_details("Selected interns will receive a stipend of INR 15,000 per month.", "Software Intern")
    assert result["stipend_status"] == "paid"
    assert result["stipend_min"] == 15000
    assert result["stipend_max"] == 15000
    assert result["currency"] == "INR"
    assert result["stipend_period"] == "monthly"
    assert "15,000" in result["stipend_evidence"]


def test_rupee_range_and_k_notation():
    result = _stipend_details("Monthly stipend: ₹10,000 - ₹20,000.", "Intern")
    assert result["stipend_min"] == 10000
    assert result["stipend_max"] == 20000
    mixed_range = _stipend_details("Stipend: ₹10,000–20,000 per month", "Intern")
    assert mixed_range["stipend_min"] == 10000
    assert mixed_range["stipend_max"] == 20000
    result_k = _stipend_details("Stipend: INR 12k/month", "Intern")
    assert result_k["stipend_min"] == 12000
    assert result_k["stipend_period"] == "monthly"
    bare = _stipend_details("Interns will receive 15000 per month as stipend", "Intern")
    assert bare["stipend_min"] == 15000
    assert bare["stipend_status"] == "paid"


def test_unpaid_and_undisclosed_are_not_misclassified():
    assert _stipend_details("This is an unpaid internship.", "Intern")["stipend_status"] == "unpaid"
    assert _stipend_details("Stipend will be discussed during interview.", "Intern")["stipend_status"] == "undisclosed"


def test_company_first_ats_result_is_attributed_to_employer():
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from app.db.base import Base
    from app.models import Company, Job, JobSource
    from app.data.company_registry import TARGET_COMPANIES
    from app.services.discovery import _save_result

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    employer = next(item for item in TARGET_COMPANIES if item["name"] == "Tata Consultancy Services")
    item = {
        "title": "Software Engineering Intern - TCS",
        "url": "https://jobs.smartrecruiters.com/TCS/12345-software-engineering-intern",
        "content": "TCS is hiring interns in India. Stipend: INR 15,000 per month.",
        "location": "Pune, India",
    }
    with Session(engine) as db:
        _save_result(db, item, company_hint=employer, source_name="Official company careers")
        db.commit()
        company = db.scalar(select(Company).where(Company.name == "Tata Consultancy Services"))
        job = db.scalar(select(Job).where(Job.company_id == company.id))
        source = db.scalar(select(JobSource).where(JobSource.job_id == job.id))
        assert company is not None
        assert job.stipend_min == 15000
        assert job.application_url == item["url"]
        assert source.source_name == "Official company careers"
