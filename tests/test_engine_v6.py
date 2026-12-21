import socket
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.models import AgentRun, CandidateProfile, CandidateSkill, Company, Job
from app.schemas.common import CompanyCreate
from app.services.ats_connectors import detect_ats_from_url
from app.services.discovery import run_discovery, verify_job
from app.services.extractor import (
    clean_job_title,
    evaluate_job_relevance,
    extract_compensation,
    extract_eligibility,
    extract_location,
    extract_skills,
    fetch_page_enrichment,
    infer_domain,
    infer_work_mode,
    ppo_status,
    resolve_company_identity,
)
from app.services.matching import score_job


def test_ctc_lpa_and_dual_compensation_extraction():
    ctc_only = extract_compensation(
        "Graduate Software Engineer. Annual CTC: ₹8 - 12 LPA based on interview performance.",
        "Graduate Engineer",
    )
    assert ctc_only["stipend_status"] == "paid"
    assert ctc_only["stipend_min"] is None
    assert ctc_only["ctc_min"] == 800000
    assert ctc_only["ctc_max"] == 1200000
    assert ctc_only["ctc_currency"] == "INR"
    assert ctc_only["compensation_type"] == "ctc"

    both = extract_compensation(
        "6-month internship with stipend of ₹35,000 - 45,000 PM. Full-time conversion PPO CTC: 14 LPA.",
        "SDE Intern",
    )
    assert both["stipend_status"] == "paid"
    assert both["stipend_min"] == 35000
    assert both["stipend_max"] == 45000
    assert both["stipend_period"] == "monthly"
    assert both["ctc_min"] == 1400000
    assert both["ctc_max"] == 1400000
    assert both["compensation_type"] == "both"
    assert ppo_status("Full-time conversion based on performance") == "indicated"


def test_compensation_rejects_batch_years_and_cgpa_false_positives():
    res = extract_compensation(
        "Open to 2026 batch and 2027 batch students with 8.0 CGPA. Competitive stipend offered.",
        "Software Intern",
    )
    assert res["stipend_min"] is None
    assert res["ctc_min"] is None
    assert res["stipend_status"] == "paid"

    undisclosed = extract_compensation(
        "Open to 2026 batch and 2027 batch students with 8.0 CGPA. Stipend as per industry standards.",
        "Software Intern",
    )
    assert undisclosed["stipend_min"] is None
    assert undisclosed["ctc_min"] is None
    assert undisclosed["stipend_status"] == "undisclosed"


def test_skills_location_work_mode_domain_and_eligibility():
    desc = (
        "Looking for Backend Intern in Bangalore / Remote (Hybrid). "
        "Required: Python, C++, C#, FastAPI, PostgreSQL, Node.js, CI/CD, Docker. "
        "Eligibility: B.Tech 2026 or 2027 batch, minimum CGPA 7.5, 0-1 years experience. Duration: 6 months."
    )
    skills = extract_skills(desc, "Backend Developer Intern")
    for expected in ("Python", "C++", "C#", "FastAPI", "PostgreSQL", "Node.js", "CI/CD", "Docker"):
        assert expected in skills, f"Missing {expected} from {skills}"

    loc, country = extract_location(None, "Backend Intern", desc)
    assert "Bengaluru" in loc
    assert country == "India"
    assert infer_work_mode(loc, "Backend Intern", desc) == "hybrid"
    assert infer_domain("Backend Developer Intern", desc, skills) == "Backend Development"

    elig = extract_eligibility("Backend Intern", desc, "internship")
    assert elig["min_cgpa"] == 7.5
    assert elig["graduation_year_min"] == 2026
    assert elig["graduation_year_max"] == 2027
    assert "B.Tech" in elig["degrees"]


def test_company_identity_never_uses_aggregator_or_co_tld():
    name1, _, _, _ = resolve_company_identity(
        "https://internshala.com/internship/detail/backend-intern-at-cred",
        "Backend Engineering Intern at CRED | Internshala",
        "CRED is hiring interns in Bengaluru.",
    )
    assert name1 == "CRED"

    name2, _, _, _ = resolve_company_identity(
        "https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/Bengaluru/SWE-Intern_JR123",
        "Software Engineering Intern",
        "NVIDIA India",
    )
    assert name2 == "NVIDIA"

    name3, _, _, _ = resolve_company_identity(
        "https://careers.acmecorp.co.in/jobs/123",
        "Python Intern",
        "Pune, India",
    )
    assert name3 == "Acmecorp"
    assert clean_job_title("Backend Intern - Razorpay | LinkedIn", "Razorpay") == "Backend Intern"


def test_ats_url_detection_supports_all_major_platforms():
    assert detect_ats_from_url("https://job-boards.greenhouse.io/razorpaysoftwareprivatelimited/jobs/123") == {
        "provider": "greenhouse",
        "board": "razorpaysoftwareprivatelimited",
    }
    assert detect_ats_from_url("https://jobs.lever.co/meesho/abc-123") == {"provider": "lever", "board": "meesho"}
    assert detect_ats_from_url("https://jobs.ashbyhq.com/commure/xyz") == {"provider": "ashby", "board": "commure"}
    assert detect_ats_from_url("https://jobs.smartrecruiters.com/Freshworks/12345") == {
        "provider": "smartrecruiters",
        "board": "Freshworks",
    }
    assert detect_ats_from_url("https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/job/123")["provider"] == "workday"


def test_relevance_rejects_blogs_senior_and_foreign_roles():
    ok_blog, _, _ = evaluate_job_relevance(
        "Top 10 Software Internships in India",
        "Here are tips on how to get an internship in Pune India.",
        "https://medium.com/blog/top-10-internships",
        "Pune, India",
        "Software Engineering",
        "internship",
        {},
        "third_party",
    )
    assert not ok_blog

    ok_senior, _, _ = evaluate_job_relevance(
        "Senior Staff Backend Engineer",
        "Requires 6+ years of experience building distributed systems in Bengaluru, India.",
        "https://company.com/careers/staff-eng",
        "Bengaluru, India",
        "Backend Development",
        "full_time",
        {"min_experience_years": 6},
        "official_company",
        profile_grad_year=2027,
    )
    assert not ok_senior

    ok_valid, rel, _ = evaluate_job_relevance(
        "Software Engineering Intern",
        "Build Python FastAPI services in Bengaluru, India. Stipend ₹30,000/month.",
        "https://razorpay.com/jobs/123",
        "Bengaluru, India",
        "Backend Development",
        "internship",
        {"min_experience_years": 0},
        "official_company",
        profile_domains=["Backend Development"],
        profile_skills=["Python", "FastAPI"],
        profile_grad_year=2027,
    )
    assert ok_valid and rel >= 75.0


def test_matching_uses_resume_aliases_and_rejects_domain_false_positives():
    profile = CandidateProfile(
        full_name="Test",
        degree="B.Tech CS",
        graduation_year=2027,
        cgpa=8.5,
        preferred_locations=["Bengaluru", "Remote India"],
        preferred_domains=["Software Engineering", "AI / ML"],
        work_modes=["remote", "hybrid"],
        resume_text="Built FastAPI microservices with PostgreSQL, React.js, Docker, and Machine Learning models.",
    )
    good_job = Job(
        company_id=1,
        title="Backend & ML Intern",
        normalized_title="backend ml intern",
        description="Work with Python, FastAPI, Postgres, ReactJS, and ML.",
        domain="AI / ML",
        location="Bangalore, India",
        country="India",
        work_mode="hybrid",
        employment_type="internship",
        experience_level="internship",
        required_skills=["Python", "FastAPI", "PostgreSQL", "React", "Machine Learning"],
        eligibility={"min_cgpa": 7.0, "graduation_year_min": 2026, "graduation_year_max": 2027},
        ppo_status="indicated",
        source_tier="official_company",
    )
    score, breakdown, _ = score_job(profile, ["Python"], good_job, use_llm=False)
    assert breakdown["skills"] >= 95.0
    assert breakdown["location"] == 100.0
    assert score >= 85.0

    # Civil Engineering must NOT match Software Engineering domain 100%
    civil_job = Job(
        company_id=2,
        title="Civil Engineering Site Intern",
        normalized_title="civil engineering site intern",
        description="Site supervision in Pune, India. 5+ years preferred.",
        domain="Civil Engineering",
        location="Pune, India",
        country="India",
        employment_type="internship",
        experience_level="senior (4+ years)",
        required_skills=["AutoCAD"],
        eligibility={"min_experience_years": 5},
        ppo_status="unknown",
        source_tier="third_party",
    )
    bad_score, bad_bd, _ = score_job(profile, ["Python"], civil_job, use_llm=False)
    assert bad_bd["domain"] < 60.0
    assert bad_score <= 39.0


def test_discovery_prioritizes_official_and_ats_with_bounded_third_party():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    fake_ats_jobs = [
        {
            "url": f"https://job-boards.greenhouse.io/razorpaysoftwareprivatelimited/jobs/{100 + i}",
            "title": f"Backend Intern {i}",
            "content": f"Join Razorpay in Bengaluru, India. Python FastAPI SQL. Stipend ₹40,000 per month.",
            "location": "Bengaluru, India",
            "source_name": "Greenhouse ATS",
        }
        for i in range(6)
    ]

    def fake_tavily(query, max_results, include_domains=None, exclude_domains=None, days=90):
        if include_domains and "wellfound.com" in include_domains:
            return [
                {
                    "url": f"https://internshala.com/internship/detail/sde-intern-{i}",
                    "title": f"SDE Intern {i} at Startup{i} | Internshala",
                    "content": "Startup hiring software engineering intern in Pune, India. Stipend ₹15,000/month.",
                }
                for i in range(8)
            ]
        if exclude_domains:
            return [
                {
                    "url": f"https://careers.zoho.com/jobs/software-intern-{i}",
                    "title": f"Software Developer Intern {i}",
                    "content": "Zoho Chennai, India. Java Python SQL. CTC: 8 LPA after internship.",
                }
                for i in range(4)
            ]
        return []

    with Session(engine) as db:
        with (
            patch("app.services.discovery.settings.tavily_api_key", "test-key"),
            patch("app.services.discovery.harvest_all_ats_boards", return_value=fake_ats_jobs),
            patch("app.services.discovery._search_tavily", side_effect=fake_tavily),
            patch("app.services.extractor.fetch_page_enrichment", return_value={"fetched": False, "skipped": True}),
        ):
            res = run_discovery(db, query=None, locations=None, max_results=20, include_third_party=True, max_third_party_ratio=0.25)
            assert res["status"] == "completed"
            saved_jobs = list(db.scalars(select(Job)).all())
            official_or_ats = sum(1 for j in saved_jobs if j.source_tier in ("official_company", "company_ats"))
            third_party = sum(1 for j in saved_jobs if j.source_tier == "third_party")
            assert official_or_ats == 10
            assert 1 <= third_party <= 4
            assert third_party < official_or_ats
            # Verify CTC was parsed on Zoho jobs
            zoho_jobs = [j for j in saved_jobs if "zoho" in (j.application_url or "")]
            assert zoho_jobs and zoho_jobs[0].ctc_min == 800000


def test_json_ld_parsing_and_career_hub_link_extraction():
    from app.services.extractor import extract_full_job_record, extract_job_links_from_hub

    hub_html = """
    <html><head><title>Careers at ExampleTech</title></head><body>
      <a href="/jobs/software-engineer-intern-bengaluru">Software Engineer Intern - Bengaluru</a>
      <a href="/blog/life-at-exampletech">Life at ExampleTech</a>
      <a href="https://boards.greenhouse.io/exampletech/jobs/999">Backend Intern (India)</a>
      <a href="https://linkedin.com/jobs/view/123">LinkedIn</a>
    </body></html>
    """
    links = extract_job_links_from_hub("https://exampletech.com/careers", hub_html)
    assert "https://exampletech.com/jobs/software-engineer-intern-bengaluru" in links
    assert "https://boards.greenhouse.io/exampletech/jobs/999" in links
    assert all("linkedin.com" not in l and "/blog/" not in l for l in links)

    class FakeResp:
        status_code = 200
        url = "https://careers.exampletech.com/jobs/swe-intern"
        headers = {"content-type": "text/html"}
        text = """
        <html><head>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org/",
          "@type": "JobPosting",
          "title": "Software Engineering Intern",
          "description": "<p>Join our Bengaluru team. Python, FastAPI, Docker. Paid internship.</p>",
          "datePosted": "2026-11-20",
          "employmentType": "INTERN",
          "jobLocationType": "TELECOMMUTE",
          "hiringOrganization": {"@type": "Organization", "name": "ExampleTech"},
          "jobLocation": {"@type": "Place", "address": {"@type": "PostalAddress", "addressLocality": "Bengaluru", "addressCountry": "IN"}},
          "baseSalary": {"@type": "MonetaryAmount", "currency": "INR", "value": {"@type": "QuantitativeValue", "minValue": 30000, "maxValue": 40000, "unitText": "MONTH"}}
        }
        </script></head><body><main><h1>Software Engineering Intern</h1></main></body></html>
        """

    with (
        patch(
            "app.services.extractor.socket.getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        ),
        patch("app.services.extractor.httpx.get", return_value=FakeResp()),
    ):
        rec = extract_full_job_record(
            url="https://careers.exampletech.com/jobs/swe-intern",
            raw_title="Careers",
            raw_content="short snippet",
            enrich_live=True,
        )
    assert rec["company_name"] == "ExampleTech"
    assert rec["stipend_min"] == 30000
    assert rec["stipend_max"] == 40000
    assert rec["work_mode"] == "remote"
    assert rec["source_tier"] == "official_company"
    assert rec["verified_live"] is True
    assert "Python" in rec["required_skills"] and "FastAPI" in rec["required_skills"]


def test_api_routes_source_tier_ctc_filter_and_re_extract():
    from fastapi.testclient import TestClient
    from app.db.session import SessionLocal
    from app.main import app

    with TestClient(app) as client:
        db = SessionLocal()
        try:
            suffix = uuid.uuid4().hex[:8]
            comp_name = f"RouteTestCorp_{suffix}"
            comp = Company(
                name=comp_name,
                website=f"https://routetest-{suffix}.in",
                careers_url=f"https://routetest-{suffix}.in/careers",
            )
            db.add(comp)
            db.flush()
            j1 = Job(
                company_id=comp.id,
                title="Graduate SDE",
                normalized_title=f"graduate sde route test {suffix}",
                description="Full time role in Pune, India. Annual CTC: 10 LPA. Skills: Python, PostgreSQL.",
                location="Pune, India",
                country="India",
                employment_type="graduate",
                hiring_status="active",
                ppo_status="unknown",
                stipend_status="undisclosed",
                source_tier="official_company",
            )
            j2 = Job(
                company_id=comp.id,
                title="Web Intern",
                normalized_title=f"web intern route test {suffix}",
                description="Bengaluru, India. Stipend ₹15,000/month.",
                location="Bengaluru, India",
                country="India",
                employment_type="internship",
                hiring_status="active",
                ppo_status="unknown",
                stipend_status="paid",
                stipend_min=15000,
                stipend_max=15000,
                currency="INR",
                source_tier="third_party",
            )
            db.add_all([j1, j2])
            db.commit()
        finally:
            db.close()

        re_res = client.post("/api/v1/jobs/re-extract?fetch_live=false")
        assert re_res.status_code == 200
        assert re_res.json()["updated"] >= 1

        ctc_jobs = client.get("/api/v1/jobs?source_tier=official_only&min_ctc=800000&sort=ctc").json()
        assert any(j["company_name"] == comp_name and j["title"] == "Graduate SDE" and j["ctc_min"] == 1000000 for j in ctc_jobs)
        assert all(j["source_tier"] in ("official_company", "company_ats") for j in ctc_jobs)


def test_live_edge_cases_foreign_boilerplate_billion_and_unknown_aggregators():
    from app.services.extractor import classify_source_tier, india_relevant

    # Foreign cities in title or explicit location must be rejected even if footer mentions Bengaluru
    assert not india_relevant(
        "In-Office",
        "We have global offices in Austin, Bengaluru, London, and San Francisco.",
        "Software Engineer Intern (2027) - Austin, TX",
    )
    assert not india_relevant(
        "Sunnyvale",
        "Join Applied Intuition in Sunnyvale, CA. Partners include AWS.",
        "Forward Deployed Engineer - New Grad",
    )
    assert not india_relevant("YE; IQ; SA", "Remote opportunity", "AI/ML Intern")

    # Billion-dollar press releases must NEVER turn into $9/month stipends
    ey_comp = extract_compensation("PE/VC investments reach US$8.7 billion October 2026, highest monthly level.", "Programs")
    assert ey_comp["stipend_min"] is None

    # Unknown 3rd-party sites posting another company's job must NEVER classify as official_company
    assert classify_source_tier("https://randomjobsblog.example/juspay-sde", company_name="JUSPAY") == "third_party"
    assert classify_source_tier("https://careers.juspay.in/jobs/sde", company_name="JUSPAY") == "official_company"

    # US state "IN" (Indiana) in "(USA) IN INDIANAPOLIS" must NEVER match India
    assert not india_relevant("(USA) IN INDIANAPOLIS 03529 WM SUPERCENTER", "Walmart Supercenter", "Pharmacy Pre-Grad Intern")

    # Non-tech Payroll / HR / Pharmacy roles must be rejected for CS/software profiles
    ok_payroll, _, _ = evaluate_job_relevance(
        "Payroll Industrial Trainee",
        "Payroll accounting in Bengaluru, India.",
        "https://www.rubrik.com/company/careers/departments/job.8305308",
        "Bengaluru, India",
        "Software Engineering",
        "internship",
        {},
        "official_company",
    )
    assert not ok_payroll

    # Huge 64-bit / phone-like numbers must never overflow PostgreSQL 32-bit INTEGER
    huge_comp = extract_compensation(
        "Call +91 9876543210. Stipend: ₹9876543210 per month. Annual salary $9,999,999,999 per year.",
        "Software Intern",
    )
    assert huge_comp["stipend_min"] is None
    assert huge_comp["ctc_min"] is None


def test_ppo_status_word_boundaries():
    for false_text in (
        "Great learning opportunity with dedicated mentors.",
        "Customer support and opposite shift availability.",
        "We suppose candidates enjoy building distributed systems.",
    ):
        assert ppo_status(false_text) == "unknown", false_text

    for indicated_text in (
        "Internship with PPO based on performance.",
        "Pre-Placement Offer (PPO) available.",
        "PPO opportunity for top interns.",
        "Potential pre-placement offer upon completion.",
        "Eligible for return offer after summer.",
        "High performers get FTE conversion.",
    ):
        assert ppo_status(indicated_text) == "indicated", indicated_text

    assert ppo_status("PPO guaranteed upon successful internship completion.") == "confirmed"


def test_fetch_page_enrichment_blocks_ssrf_and_unsafe_redirects():
    blocked_urls = (
        "file:///etc/passwd",
        "ftp://example.com/file",
        "http://127.0.0.1:8000/api/v1/health",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/",
        "http://192.168.1.1/",
        "http://localhost/admin",
    )
    for bad_url in blocked_urls:
        with patch("app.services.extractor.httpx.get") as mock_get:
            res = fetch_page_enrichment(bad_url)
            assert res["fetched"] is False, bad_url
            assert not mock_get.called, f"httpx.get called for {bad_url}"

    for bad_ip in ("127.0.0.1", "169.254.169.254"):
        with (
            patch(
                "app.services.extractor.socket.getaddrinfo",
                return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (bad_ip, 443))],
            ),
            patch("app.services.extractor.httpx.get") as mock_get,
        ):
            res = fetch_page_enrichment("https://rebind.example/jobs/intern")
            assert res["fetched"] is False
            assert not mock_get.called

    with (
        patch("app.services.extractor.socket.getaddrinfo", side_effect=socket.gaierror("DNS failed")),
        patch("app.services.extractor.httpx.get") as mock_get,
    ):
        res = fetch_page_enrichment("https://unresolvable.example/jobs/intern")
        assert res["fetched"] is False
        assert not mock_get.called

    class RedirectToMetaResp:
        status_code = 302
        url = "https://public.example/start"
        headers = {"location": "http://169.254.169.254/latest/meta-data/"}
        text = ""

    with (
        patch(
            "app.services.extractor.socket.getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        ),
        patch("app.services.extractor.httpx.get", return_value=RedirectToMetaResp()) as mock_get,
    ):
        res = fetch_page_enrichment("https://public.example/start")
        assert res["fetched"] is False
        assert mock_get.call_count == 1

    class RedirectToPublicResp:
        status_code = 302
        url = "https://public.example/start"
        headers = {"location": "https://careers.public.example/jobs/intern"}
        text = ""

    class PublicTargetResp:
        status_code = 200
        url = "https://careers.public.example/jobs/intern"
        headers = {"content-type": "text/html"}
        text = "<html><head><title>SWE Intern</title></head><body><main><h1>Software Engineering Intern</h1><p>Bengaluru, India</p></main></body></html>"

    with (
        patch(
            "app.services.extractor.socket.getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        ),
        patch(
            "app.services.extractor.httpx.get",
            side_effect=[RedirectToPublicResp(), PublicTargetResp()],
        ) as mock_get,
    ):
        res = fetch_page_enrichment("https://public.example/start")
        assert res["fetched"] is True
        assert res["http_status"] == 200
        assert res["final_url"] == "https://careers.public.example/jobs/intern"
        assert res["page_title"] == "Software Engineering Intern"
        assert mock_get.call_count == 2
        assert mock_get.call_args_list[1].args[0] == "https://careers.public.example/jobs/intern"


def test_matching_rejects_empty_domain_and_foreign_in_substrings():
    profile = CandidateProfile(
        full_name="Test",
        preferred_locations=["India", "Bengaluru"],
        preferred_domains=["Software Engineering", "AI / ML"],
        work_modes=["remote", "hybrid", "onsite"],
    )

    for empty_dom in (None, ""):
        non_tech = Job(
            company_id=1,
            title="Supply Chain Operations",
            normalized_title="supply chain operations",
            domain=empty_dom,
            location="Pune, India",
            country="India",
            employment_type="internship",
        )
        _, bd, _ = score_job(profile, ["Python"], non_tech, use_llm=False)
        assert bd["domain"] < 100.0, f"Unexpected 100% domain match for domain={empty_dom!r}: {bd}"

    for city, country in (
        ("Austin, TX", "United States"),
        ("Berlin, Germany", "Germany"),
        ("Dublin, Ireland", "Ireland"),
        ("Indianapolis, IN", None),
    ):
        foreign_job = Job(
            company_id=1,
            title="SWE Intern",
            normalized_title="swe intern",
            domain="Software Engineering",
            location=city,
            country=country,
            employment_type="internship",
        )
        _, bd, _ = score_job(profile, ["Python"], foreign_job, use_llm=False)
        assert bd["location"] < 50.0, f"Foreign location {city!r} scored {bd['location']}"

    for city in ("Pune, IN", "Bengaluru, IND"):
        india_job = Job(
            company_id=1,
            title="SWE Intern",
            normalized_title="swe intern",
            domain="Software Engineering",
            location=city,
            country="India",
            employment_type="internship",
        )
        _, bd, _ = score_job(profile, ["Python"], india_job, use_llm=False)
        assert bd["location"] == 100.0, f"India location {city!r} scored {bd['location']}"


def test_verify_job_skips_conflicting_location_update():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    LocalSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with LocalSession() as db:
        comp = Company(name="ExampleTech", website="https://exampletech.com")
        db.add(comp)
        db.flush()
        existing_job = Job(
            company_id=comp.id,
            title="Backend Intern",
            normalized_title="backend intern",
            location="Bengaluru, India",
            country="India",
            employment_type="internship",
            application_url="https://careers.exampletech.com/jobs/1",
            hiring_status="active",
        )
        target_job = Job(
            company_id=comp.id,
            title="Backend Intern",
            normalized_title="backend intern",
            location="Not specified",
            country="India",
            employment_type="internship",
            application_url="https://careers.exampletech.com/jobs/2",
            hiring_status="uncertain",
        )
        db.add_all([existing_job, target_job])
        db.commit()

        fake_page = {
            "fetched": True,
            "http_status": 200,
            "closed": False,
            "final_url": "https://careers.exampletech.com/jobs/2",
            "ld_title": target_job.title,
            "ld_description": "Backend Intern in Bengaluru, India.",
            "ld_location": "Bengaluru, India",
        }
        with (
            patch("app.services.discovery.fetch_ats_job_detail", return_value=None),
            patch("app.services.discovery.fetch_page_enrichment", return_value=fake_page),
        ):
            res = verify_job(db, target_job)
        db.commit()
        assert res["status"] == "active"
        assert target_job.location == "Not specified"


def test_company_create_validates_http_urls():
    for bad_kwargs in (
        {"name": "SafeCorp", "careers_url": "javascript:alert(1)"},
        {"name": "SafeCorp", "website": "ftp://safecorp.in"},
        {"name": "SafeCorp", "careers_url": "data:text/html,hi"},
        {"name": "   ", "website": "https://safecorp.in"},
    ):
        try:
            CompanyCreate(**bad_kwargs)
            raise AssertionError(f"Expected ValidationError for {bad_kwargs}")
        except ValidationError:
            pass

    valid = CompanyCreate(name="  SafeCorp  ", website="https://safecorp.in", careers_url="  ")
    assert valid.name == "SafeCorp"
    assert valid.careers_url is None

    from app.main import app

    with TestClient(app) as client:
        unique_name = f"SafeCorp_{uuid.uuid4().hex[:8]}"
        bad_res = client.post(
            "/api/v1/companies",
            json={"name": unique_name, "careers_url": "javascript:alert(1)"},
        )
        assert bad_res.status_code in (400, 422), bad_res.text

        ok_res = client.post(
            "/api/v1/companies",
            json={"name": unique_name, "careers_url": "https://example.com/careers"},
        )
        assert ok_res.status_code == 200, ok_res.text
        assert ok_res.json()["name"] == unique_name


def test_discovery_run_async_and_sync_routes():
    from app.main import app

    with TestClient(app) as client:
        def _fake_async_discovery(**kwargs):
            bg_db = kwargs["db"]
            assert isinstance(bg_db, Session)
            run_id = kwargs["existing_run_id"]
            assert isinstance(run_id, int) and run_id > 0
            queued_row = bg_db.get(AgentRun, run_id)
            assert queued_row is not None
            assert queued_row.status == "queued"
            queued_row.status = "completed"
            queued_row.items_found = 3
            bg_db.commit()
            return {
                "run_id": run_id,
                "status": "completed",
                "companies_found": 1,
                "jobs_found": 3,
                "message": "async ok",
            }

        with patch("app.api.routes.run_discovery", side_effect=_fake_async_discovery) as mock_async:
            res = client.post(
                "/api/v1/discovery/run",
                json={"query": "python intern", "async_run": True},
            )
            assert res.status_code == 200, res.text
            body = res.json()
            assert body["status"] == "queued"
            assert isinstance(body["run_id"], int) and body["run_id"] > 0
            assert body["companies_found"] == 0
            assert body["jobs_found"] == 0
            mock_async.assert_called_once()
            call_kwargs = mock_async.call_args.kwargs
            assert call_kwargs["existing_run_id"] == body["run_id"]
            assert call_kwargs["query"] == "python intern"

        runs_res = client.get("/api/v1/agents/runs")
        assert runs_res.status_code == 200, runs_res.text
        matched = [r for r in runs_res.json() if r["id"] == body["run_id"]]
        assert len(matched) == 1
        assert matched[0]["status"] == "completed"
        assert matched[0]["items_found"] == 3

        with patch(
            "app.api.routes.run_discovery",
            return_value={
                "run_id": 999,
                "status": "completed",
                "companies_found": 2,
                "jobs_found": 5,
                "message": "sync ok",
            },
        ) as mock_sync:
            sync_res = client.post(
                "/api/v1/discovery/run",
                json={"query": "backend intern"},
            )
            assert sync_res.status_code == 200, sync_res.text
            sync_body = sync_res.json()
            assert sync_body["status"] == "completed"
            assert sync_body["jobs_found"] == 5
            mock_sync.assert_called_once()
            assert "existing_run_id" not in mock_sync.call_args.kwargs

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with TestingSession() as db:
        queued_run = AgentRun(agent_name="company_first_discovery", status="queued", items_found=0)
        db.add(queued_run)
        db.commit()
        db.refresh(queued_run)

        with patch("app.services.discovery.settings.tavily_api_key", ""):
            out = run_discovery(
                db=db,
                query="python intern",
                locations=None,
                max_results=10,
                existing_run_id=queued_run.id,
            )

        assert out["run_id"] == queued_run.id
        assert out["status"] == "needs_configuration"
        db.refresh(queued_run)
        assert queued_run.status == "needs_configuration"
        assert queued_run.started_at is not None
        assert queued_run.finished_at is not None
        all_runs = list(db.scalars(select(AgentRun)).all())
        assert len(all_runs) == 1


def test_ats_and_relevance_reject_level_ii_iii_substrings_and_talent_pools():
    from app.services.ats_connectors import _quick_india_or_early_match

    for bad_title in (
        "Software Engineer II",
        "Member of Technical Staff",
        "Join Our Talent Community",
        "Maintenance Supervisor",
        "HTML Content Editor",
        "Technical Support Specialist",
    ):
        assert not _quick_india_or_early_match(bad_title, "Bengaluru, India", "India role"), bad_title
        ok, _, _ = evaluate_job_relevance(
            bad_title,
            "Join our team in Bengaluru, India with software engineers.",
            "https://company.com/careers/role-1",
            "Bengaluru, India",
            "Software Engineering",
            "full_time",
            {},
            "official_company",
        )
        assert not ok, bad_title

    assert _quick_india_or_early_match("Software Engineer Intern", "Bengaluru, India")
    assert _quick_india_or_early_match("AI / ML Intern", "Hyderabad, India")

    ok_anon, _, _ = evaluate_job_relevance(
        "Backend Intern",
        "Python FastAPI internship in Bengaluru, India.",
        "https://internshala.com/internship/1",
        "Bengaluru, India",
        "Backend Development",
        "internship",
        {},
        "third_party",
        company_name="Hiring Employer (via Job Board)",
    )
    assert not ok_anon


def test_cleanup_stale_jobs_prunes_old_closed_duplicates_and_preserves_tracked():
    from datetime import datetime, timedelta, timezone
    from app.models import ApplicationTracker
    from app.services.discovery import cleanup_stale_jobs

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    now = datetime.now(timezone.utc)

    with Session(engine) as db:
        comp = Company(name="CleanCorp", website="https://cleancorp.in")
        anon = Company(name="Hiring Employer (via Job Board)")
        db.add_all([comp, anon])
        db.flush()

        fresh = Job(
            company_id=comp.id,
            title="Backend Engineering Intern",
            normalized_title="backend engineering intern",
            description="Build FastAPI services in Bengaluru, India.",
            location="Bengaluru, India",
            country="India",
            employment_type="internship",
            hiring_status="active",
            source_tier="official_company",
            created_at=now,
        )
        dup_weak = Job(
            company_id=comp.id,
            title="Backend Engineering Intern",
            normalized_title="backend engineering intern",
            description="Build FastAPI services in Bengaluru, India.",
            location="Not specified",
            country="India",
            employment_type="internship",
            hiring_status="uncertain",
            source_tier="third_party",
            created_at=now - timedelta(days=2),
        )
        closed_untracked = Job(
            company_id=comp.id,
            title="Closed Intern",
            normalized_title="closed intern",
            description="Bengaluru, India.",
            location="Bengaluru, India",
            country="India",
            employment_type="internship",
            hiring_status="closed",
            source_tier="official_company",
            created_at=now,
        )
        stale_pub = Job(
            company_id=comp.id,
            title="Old Graduate SDE",
            normalized_title="old graduate sde",
            description="Pune, India.",
            location="Pune, India",
            country="India",
            employment_type="graduate",
            hiring_status="active",
            source_tier="official_company",
            published_at=now - timedelta(days=65),
            created_at=now - timedelta(days=65),
        )
        stale_third_party = Job(
            company_id=comp.id,
            title="Old Aggregator Intern",
            normalized_title="old aggregator intern",
            description="Pune, India.",
            location="Pune, India",
            country="India",
            employment_type="internship",
            hiring_status="uncertain",
            source_tier="third_party",
            created_at=now - timedelta(days=20),
        )
        anon_job = Job(
            company_id=anon.id,
            title="Software Intern",
            normalized_title="software intern",
            description="Bengaluru, India.",
            location="Bengaluru, India",
            country="India",
            employment_type="internship",
            hiring_status="uncertain",
            source_tier="third_party",
            created_at=now,
        )
        tracked_closed = Job(
            company_id=comp.id,
            title="Tracked Closed Role",
            normalized_title="tracked closed role",
            description="Bengaluru, India.",
            location="Bengaluru, India",
            country="India",
            employment_type="internship",
            hiring_status="closed",
            source_tier="official_company",
            created_at=now - timedelta(days=90),
        )
        db.add_all([fresh, dup_weak, closed_untracked, stale_pub, stale_third_party, anon_job, tracked_closed])
        db.flush()
        db.add(
            ApplicationTracker(
                job_id=tracked_closed.id,
                company_name="CleanCorp",
                job_title="Tracked Closed Role",
                status="applied",
            )
        )
        db.commit()

        summary = cleanup_stale_jobs(db)
        assert summary["deleted"] == 5
        assert summary["remaining"] == 2
        remaining_titles = {j.title for j in db.scalars(select(Job)).all()}
        assert remaining_titles == {"Backend Engineering Intern", "Tracked Closed Role"}


def test_select_diverse_records_balances_companies_and_cleanup_route():
    from app.main import app
    from app.services.discovery import _select_diverse_records

    records = [
        ({"company_name": "BigCo", "relevance_score": 95 - i, "title": f"Role {i}"}, "ATS")
        for i in range(10)
    ] + [
        ({"company_name": "SmallCo", "relevance_score": 82, "title": "Small Role"}, "Official"),
        ({"company_name": "OtherCo", "relevance_score": 80, "title": "Other Role"}, "Official"),
    ]
    selected = _select_diverse_records(records, cap=8, per_company_cap=4)
    big_count = sum(1 for r, _ in selected if r["company_name"] == "BigCo")
    assert big_count == 4
    assert any(r["company_name"] == "SmallCo" for r, _ in selected)
    assert any(r["company_name"] == "OtherCo" for r, _ in selected)

    with TestClient(app) as client:
        res = client.post("/api/v1/jobs/cleanup")
        assert res.status_code == 200, res.text
        body = res.json()
        assert "deleted" in body and "remaining" in body

        jobs_default = client.get("/api/v1/jobs").json()
        assert all(j["hiring_status"] != "closed" for j in jobs_default)
