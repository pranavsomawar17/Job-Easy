from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field

class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

class CandidateProfileCreate(BaseModel):
    full_name: str = "Candidate"
    degree: str | None = None
    specialization: str | None = None
    graduation_year: int | None = Field(default=None, ge=2000, le=2100)
    cgpa: float | None = Field(default=None, ge=0, le=10)
    preferred_locations: list[str] = Field(default_factory=lambda: ["India", "Pune", "Mumbai", "Bengaluru", "Hyderabad", "Remote India"])
    preferred_domains: list[str] = Field(default_factory=lambda: ["Software Engineering", "Backend Development", "AI / ML", "Data Analytics", "Android Development", "Frontend Development"])
    work_modes: list[str] = Field(default_factory=lambda: ["remote", "hybrid", "onsite"])

class CandidateProfileRead(CandidateProfileCreate, ORMModel):
    id: int

class SkillCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    proficiency: str | None = None

class SkillRead(ORMModel):
    id: int
    name: str
    proficiency: str | None

class CompanyCreate(BaseModel):
    name: str
    website: str | None = None
    careers_url: str | None = None
    industry: str | None = None
    headquarters: str | None = None

class CompanyFolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)

class CompanyFolderRead(ORMModel):
    id: int
    name: str

class CompanyPipelineUpdate(BaseModel):
    folder_id: int | None = None
    status: str = Field(pattern=r"^(discovered|shortlisted|applied|accepted|rejected)$")
    notes: str | None = None

class CompanyRead(ORMModel):
    id: int
    name: str
    website: str | None
    careers_url: str | None
    industry: str | None
    headquarters: str | None
    is_watched: bool
    folder_id: int | None = None
    folder_name: str | None = None
    pipeline_status: str = "shortlisted"
    notes: str | None = None

class JobRead(ORMModel):
    id: int
    company_id: int
    title: str
    description: str | None = None
    domain: str | None
    location: str | None
    country: str | None = None
    work_mode: str | None
    employment_type: str
    ppo_status: str
    hiring_status: str
    application_url: str | None
    required_skills: list[str]
    stipend_min: int | None = None
    stipend_max: int | None = None
    currency: str | None = None
    stipend_status: str = "undisclosed"
    stipend_period: str | None = None
    stipend_evidence: str | None = None
    last_verified_at: Any | None
    match_score: float | None = None
    match_explanation: str | None = None
    company_name: str | None = None
    source_name: str | None = None

class AgentRunRead(ORMModel):
    id: int
    agent_name: str
    status: str
    items_found: int
    error_message: str | None

class DiscoveryRequest(BaseModel):
    query: str | None = None
    locations: list[str] | None = None
    max_results: int = Field(default=15, ge=1, le=50)

class DiscoveryResponse(BaseModel):
    run_id: int
    status: str
    companies_found: int
    jobs_found: int
    message: str

class MatchRead(BaseModel):
    job_id: int
    score: float
    breakdown: dict[str, float]
    explanation: str


class ApplicationCreate(BaseModel):
    job_id: int | None = None
    company_name: str | None = None
    job_title: str | None = None
    application_url: str | None = None
    status: str = Field(default="applied", pattern=r"^(saved|applied|assessment|interview|selected|rejected|withdrawn)$")
    applied_at: datetime | None = None
    status_check_url: str | None = None
    notes: str | None = None


class ApplicationUpdate(BaseModel):
    status: str = Field(pattern=r"^(saved|applied|assessment|interview|selected|rejected|withdrawn)$")
    applied_at: datetime | None = None
    status_check_url: str | None = None
    notes: str | None = None


class ApplicationRead(ORMModel):
    id: int
    job_id: int | None
    company_name: str
    job_title: str
    application_url: str | None
    status: str
    applied_at: Any | None
    status_check_url: str | None
    notes: str | None
