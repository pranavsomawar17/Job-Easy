from datetime import datetime, timezone
from sqlalchemy import (
    Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text,
    UniqueConstraint, Index
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base

def utcnow():
    return datetime.now(timezone.utc)

class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

class CandidateProfile(TimestampMixin, Base):
    __tablename__ = "candidate_profiles"
    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(160), default="Candidate")
    degree: Mapped[str | None] = mapped_column(String(160))
    specialization: Mapped[str | None] = mapped_column(String(160))
    graduation_year: Mapped[int | None] = mapped_column(Integer)
    cgpa: Mapped[float | None] = mapped_column(Float)
    preferred_locations: Mapped[list] = mapped_column(JSON, default=list)
    preferred_domains: Mapped[list] = mapped_column(JSON, default=list)
    work_modes: Mapped[list] = mapped_column(JSON, default=lambda: ["remote", "hybrid", "onsite"])
    resume_text: Mapped[str | None] = mapped_column(Text)
    resume_filename: Mapped[str | None] = mapped_column(String(255))
    skills: Mapped[list["CandidateSkill"]] = relationship(back_populates="candidate", cascade="all, delete-orphan")

class CandidateSkill(TimestampMixin, Base):
    __tablename__ = "candidate_skills"
    __table_args__ = (UniqueConstraint("candidate_id", "name", name="uq_candidate_skill"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidate_profiles.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100), index=True)
    proficiency: Mapped[str | None] = mapped_column(String(40))
    candidate: Mapped[CandidateProfile] = relationship(back_populates="skills")

class Company(TimestampMixin, Base):
    __tablename__ = "companies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    website: Mapped[str | None] = mapped_column(String(500))
    careers_url: Mapped[str | None] = mapped_column(String(1000))
    description: Mapped[str | None] = mapped_column(Text)
    industry: Mapped[str | None] = mapped_column(String(160))
    headquarters: Mapped[str | None] = mapped_column(String(255))
    size_range: Mapped[str | None] = mapped_column(String(80))
    is_watched: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sources: Mapped[list["CompanySource"]] = relationship(back_populates="company", cascade="all, delete-orphan")
    jobs: Mapped[list["Job"]] = relationship(back_populates="company")

class CompanySource(TimestampMixin, Base):
    __tablename__ = "company_sources"
    __table_args__ = (UniqueConstraint("company_id", "url", name="uq_company_source_url"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"))
    source_type: Mapped[str] = mapped_column(String(60))
    url: Mapped[str] = mapped_column(String(1200))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    company: Mapped[Company] = relationship(back_populates="sources")


class CompanyFolder(TimestampMixin, Base):
    __tablename__ = "company_folders"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)


class CompanyPipeline(TimestampMixin, Base):
    __tablename__ = "company_pipeline"
    __table_args__ = (UniqueConstraint("company_id", name="uq_company_pipeline_company"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    folder_id: Mapped[int | None] = mapped_column(ForeignKey("company_folders.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="shortlisted", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    updated_manually: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class HiringSignal(TimestampMixin, Base):
    __tablename__ = "hiring_signals"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    signal_type: Mapped[str] = mapped_column(String(80))
    summary: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(String(1200))
    confidence: Mapped[float | None] = mapped_column(Float)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class Job(TimestampMixin, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        Index("ix_jobs_status_location", "hiring_status", "location"),
        UniqueConstraint("company_id", "normalized_title", "location", name="uq_job_company_title_location"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(255), index=True)
    normalized_title: Mapped[str] = mapped_column(String(255))
    domain: Mapped[str | None] = mapped_column(String(100), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(255), index=True)
    country: Mapped[str | None] = mapped_column(String(100), default="India")
    work_mode: Mapped[str | None] = mapped_column(String(40))
    employment_type: Mapped[str] = mapped_column(String(50), default="internship")
    experience_level: Mapped[str | None] = mapped_column(String(80))
    required_skills: Mapped[list] = mapped_column(JSON, default=list)
    eligibility: Mapped[dict] = mapped_column(JSON, default=dict)
    stipend_min: Mapped[int | None] = mapped_column(Integer)
    stipend_max: Mapped[int | None] = mapped_column(Integer)
    stipend_status: Mapped[str] = mapped_column(String(30), default="undisclosed", nullable=False)
    stipend_period: Mapped[str | None] = mapped_column(String(30))
    stipend_evidence: Mapped[str | None] = mapped_column(Text)
    currency: Mapped[str | None] = mapped_column(String(10), default="INR")
    ctc_min: Mapped[int | None] = mapped_column(Integer)
    ctc_max: Mapped[int | None] = mapped_column(Integer)
    ctc_currency: Mapped[str | None] = mapped_column(String(10))
    ctc_evidence: Mapped[str | None] = mapped_column(Text)
    compensation_type: Mapped[str | None] = mapped_column(String(30))
    source_tier: Mapped[str | None] = mapped_column(String(30), index=True)
    relevance_score: Mapped[float | None] = mapped_column(Float)
    duration: Mapped[str | None] = mapped_column(String(80))
    ppo_status: Mapped[str] = mapped_column(String(30), default="unknown")
    hiring_status: Mapped[str] = mapped_column(String(30), default="uncertain", index=True)
    application_url: Mapped[str | None] = mapped_column(String(1200))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    company: Mapped[Company] = relationship(back_populates="jobs")
    sources: Mapped[list["JobSource"]] = relationship(back_populates="job", cascade="all, delete-orphan")
    verifications: Mapped[list["JobVerification"]] = relationship(back_populates="job", cascade="all, delete-orphan")

class JobSource(TimestampMixin, Base):
    __tablename__ = "job_sources"
    __table_args__ = (UniqueConstraint("job_id", "source_url", name="uq_job_source_url"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    source_name: Mapped[str] = mapped_column(String(100))
    source_url: Mapped[str] = mapped_column(String(1200))
    evidence_excerpt: Mapped[str | None] = mapped_column(Text)
    job: Mapped[Job] = relationship(back_populates="sources")

class JobVerification(TimestampMixin, Base):
    __tablename__ = "job_verifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(30))
    http_status: Mapped[int | None] = mapped_column(Integer)
    evidence: Mapped[str | None] = mapped_column(Text)
    checked_url: Mapped[str] = mapped_column(String(1200))
    job: Mapped[Job] = relationship(back_populates="verifications")

class JobMatch(TimestampMixin, Base):
    __tablename__ = "job_matches"
    __table_args__ = (UniqueConstraint("candidate_id", "job_id", name="uq_candidate_job_match"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidate_profiles.id", ondelete="CASCADE"))
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    score: Mapped[float] = mapped_column(Float)
    breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    explanation: Mapped[str | None] = mapped_column(Text)

class Application(TimestampMixin, Base):
    __tablename__ = "applications"
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(40), default="saved")
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    approval_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ApplicationTracker(TimestampMixin, Base):
    __tablename__ = "application_tracker"
    __table_args__ = (UniqueConstraint("job_id", name="uq_application_tracker_job"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True, nullable=True)
    company_name: Mapped[str | None] = mapped_column(String(255))
    job_title: Mapped[str | None] = mapped_column(String(255))
    application_url: Mapped[str | None] = mapped_column(String(1200))
    status: Mapped[str] = mapped_column(String(40), default="applied", nullable=False)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_check_url: Mapped[str | None] = mapped_column(String(1200))
    notes: Mapped[str | None] = mapped_column(Text)


class AgentRun(TimestampMixin, Base):
    __tablename__ = "agent_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    agent_name: Mapped[str] = mapped_column(String(100), index=True)
    status: Mapped[str] = mapped_column(String(30), default="queued")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    items_found: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)

class Notification(TimestampMixin, Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(255))
    message: Mapped[str] = mapped_column(Text)
    related_job_id: Mapped[int | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
