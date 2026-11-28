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
    preferred_locations: list[str] = Field(default_factory=lambda: ["India", "Remote worldwide"])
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
    work_mode: str | None
    employment_type: str
    ppo_status: str
    hiring_status: str
    application_url: str | None
    required_skills: list[str]
    last_verified_at: Any | None
    match_score: float | None = None
    match_explanation: str | None = None
    company_name: str | None = None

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
