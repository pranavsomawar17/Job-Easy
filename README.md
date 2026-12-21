# HireHunt AI

An India-focused, company-first internship, graduate-role, and early-career opportunity discovery platform built with **FastAPI**, **SQLAlchemy**, **PostgreSQL**, and **React + TypeScript (Vite)**.

HireHunt AI prioritizes official company career sites and public ATS job boards over noisy aggregators, verifies live postings with evidence-based checks, classifies compensation (monthly stipends and annual CTC/LPA), ranks roles against your candidate profile, and gives you a manual pipeline to track shortlisted employers and submitted applications.

> **Human-in-the-loop by design:** HireHunt AI never auto-submits applications, fabricates listings, or bypasses logins/CAPTCHAs. You review verified listings and apply directly on the employer's portal.

---

## Screenshots

### Overview Dashboard
![HireHunt AI Overview Dashboard](docs/screenshots/overview.png)

### Discover Jobs
![HireHunt AI Discover Jobs](docs/screenshots/discover-jobs.png)

---

## Key Capabilities

- **Company-First & Direct ATS Discovery**
  - Harvests public job feeds directly from **Greenhouse**, **Lever**, **Ashby**, **SmartRecruiters**, **Workable**, **Recruitee**, and **Workday CXS**.
  - Prioritizes a curated registry of **56 target employers** (`backend/app/data/company_registry.py`) and official career portals via **Tavily Search**, while bounding 3rd-party aggregator fallback results (configurable ratio, 25% default).
  - Supports asynchronous background discovery runs (`async_run: true`) with live status polling (`queued` → `running` → `completed` / `needs_configuration`).
- **Evidence-Based Extraction & Verification**
  - Parses JSON-LD `JobPosting` schema and live vacancy HTML with SSRF protection and safe redirect validation.
  - Classifies stipend status (`paid`, `unpaid`, `undisclosed`, `unclear`), parses monthly stipends (`₹15,000/month`, `INR 12k/month`) separately from annual CTC (`LPA`), extracts PPO signals (`confirmed`, `indicated`, `unknown`), and preserves compensation evidence snippets.
  - Verifies active vs. closed listings without treating an HTTP `200` alone as proof of an open role.
- **Candidate Profile & Weighted Matching**
  - Store degree, specialization, graduation year, CGPA, preferred locations/domains, skills, and searchable PDF/DOCX/TXT resume text (up to 8 MB).
  - Deterministic Python weighted scorer: **Skills (32%)**, **Education (20%)**, **Domain (18%)**, **Location (12%)**, **Experience (10%)**, and **Internship/PPO relevance (8%)**, with eligibility-conflict caps and skill alias normalization.
  - Optional **OpenAI (`gpt-4.1-mini` by default)** fit assessment and explanation when `OPENAI_API_KEY` is configured.
- **Interactive Solid-Color Bento Dashboard**
  - **Overview:** Career radar summary, pipeline statistics, compensation breakdown, source-tier mix chart, quick actions, and recent discovery activity.
  - **Discover Jobs:** Quick role/source presets plus multi-field filters (domain, location, country aliases like `IN`/`IND`, work mode, PPO status, hiring status, compensation, min stipend, min CTC LPA, min match %, verified-active-only) and sorting.
  - **Companies:** Custom employer folders and manual pipeline statuses (`discovered`, `shortlisted`, `applied`, `accepted`, `rejected`).
  - **Application Tracker:** Log applications manually or from discovered roles, update stages (`saved`, `applied`, `assessment`, `interview`, `selected`, `rejected`, `withdrawn`), and store candidate-portal status links and notes.
  - **Discovery Runs:** Inspect per-run breakdowns (official, ATS, 3rd-party, ATS boards checked) and error/configuration diagnostics.

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 19, TypeScript, Vite, Lucide Icons |
| **Backend** | Python 3.11+, FastAPI (`0.6.0`), SQLAlchemy 2, Pydantic v2 |
| **Database & Queue** | PostgreSQL 16 (or SQLite for local standalone mode), Redis 7, Celery |
| **Extraction & Search** | Tavily Search API, `httpx`, BeautifulSoup4, PyMuPDF, `python-docx` |
| **AI Scoring (Optional)** | OpenAI Chat Completions API (`gpt-4.1-mini` default via `OPENAI_MODEL`) |
| **CI** | GitHub Actions (`.github/workflows/ci.yml`) |

---

## Prerequisites

- Linux / macOS (tested on Fedora/Linux)
- **Python 3.11+**
- **Node.js 20+** and npm
- **Docker Engine** and **Docker Compose** plugin (optional if running with `--sqlite`)
- **Tavily API key** for live web search (`TAVILY_API_KEY`) — without it, discovery reports `needs_configuration` instead of returning mock data
- **OpenAI API key** *(optional)* — deterministic weighted matching works without it

---

## Quick Start

### 1. Configure environment variables

```bash
cp .env.example .env
```

Edit `.env` in the repository root and set your keys (never commit `.env`):

```env
TAVILY_API_KEY=your_tavily_api_key
OPENAI_API_KEY=your_openai_api_key
OPENAI_MODEL=gpt-4.1-mini
DATABASE_URL=postgresql+psycopg://hirehunt:hirehunt_dev_password@localhost:5432/hirehunt
REDIS_URL=redis://localhost:6379/0
CORS_ORIGINS=http://localhost:5173
```

### 2. Run with the single-command launcher

```bash
./start.sh
```

Launcher options:
- `./start.sh` — starts PostgreSQL & Redis via Docker, FastAPI on `:8000`, and Vite UI on `:5173`
- `./start.sh --docker` — builds and starts all services (`db`, `redis`, `api`, `frontend`) in Docker Compose
- `./start.sh --sqlite` — runs backend and frontend locally using SQLite (`hirehunt.db`) with no Docker required
- `./start.sh --stop` — stops local processes and Docker Compose services

Once running:
- **Frontend UI:** `http://localhost:5173`
- **Swagger / OpenAPI Docs:** `http://localhost:8000/docs`

---

## Manual Setup (Alternative)

<details>
<summary>Run PostgreSQL, FastAPI, and Vite separately</summary>

1. **Start PostgreSQL and Redis:**
   ```bash
   docker compose up -d db redis
   docker compose ps
   ```

2. **Start the FastAPI backend:**
   ```bash
   cd backend
   python -m venv .venv
   source .venv/bin/activate
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```

3. **Start the React frontend:**
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
   Vite proxies `/api` requests to `http://localhost:8000`.

</details>

---

## First-Time Workflow

1. Open **My profile** in the UI to save your candidate profile, skills, target domains, and resume (`.pdf`, `.docx`, or `.txt`).
2. Click **Run discovery** from **Overview** or **Discover jobs** to fetch official career pages, ATS boards, and bounded fallback listings.
3. Use filters in **Discover jobs** to narrow down by source tier, stipend/CTC, work mode, PPO status, match percentage, and verified active status.
4. Organize employers into custom folders and manual stages in **Companies**.
5. Click **I applied · Track** on any job card (or add external roles manually) to manage interviews, notes, and portal URLs in **Application tracker**.

---

## API Endpoints

All endpoints are served under `/api/v1`:

- **Health:** `GET /api/v1/health`
- **Profile & Resume:**
  - `GET/POST /api/v1/profile`
  - `GET/POST /api/v1/profile/skills`, `DELETE /api/v1/profile/skills/{skill_id}`
  - `POST /api/v1/profile/resume`
- **Discovery, Verification & Matching:**
  - `POST /api/v1/discovery/run`
  - `GET /api/v1/agents/runs`
  - `POST /api/v1/matching/run`, `GET /api/v1/matches`
- **Jobs:**
  - `GET /api/v1/jobs` (supports `q`, `status`, `domain`, `location`, `country`, `work_mode`, `employment_type`, `ppo_status`, `stipend_status`, `source_tier`, `min_match_score`, `min_stipend`, `max_stipend`, `min_ctc`, `verified_only`, `sort`)
  - `POST /api/v1/jobs/{job_id}/verify`
  - `POST /api/v1/jobs/verify-all`
  - `POST /api/v1/jobs/re-extract`
- **Companies & Folders:**
  - `GET/POST /api/v1/company-folders`
  - `GET/POST /api/v1/companies`
  - `PATCH /api/v1/companies/{company_id}/pipeline`
  - `POST/DELETE /api/v1/companies/{company_id}/watch`
  - `POST /api/v1/companies/{company_id}/extract`
- **Application Tracker:**
  - `GET/POST /api/v1/applications`
  - `PATCH /api/v1/applications/{application_id}`

---

## Project Structure

```text
hirehunt-ai/
├── backend/
│   ├── app/
│   │   ├── api/routes.py             # FastAPI route handlers
│   │   ├── core/config.py            # Environment & CORS configuration
│   │   ├── data/company_registry.py  # Curated employer domains & ATS metadata
│   │   ├── db/                       # SQLAlchemy engine & session setup
│   │   ├── models/entities.py        # ORM models (Profile, Company, Job, Tracker, etc.)
│   │   ├── schemas/common.py         # Pydantic request/response schemas
│   │   └── services/
│   │       ├── ats_connectors.py     # Greenhouse, Lever, Ashby, Workday, etc.
│   │       ├── discovery.py          # Discovery pipeline & verification logic
│   │       ├── extractor.py          # JSON-LD/HTML parsing, compensation & SSRF checks
│   │       └── matching.py           # Weighted scoring + optional OpenAI assessment
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── App.tsx                   # Main React workspace & views
│   │   ├── main.tsx
│   │   └── style.css                 # Solid-color bento design system
│   ├── Dockerfile
│   ├── index.html
│   ├── nginx.conf
│   ├── package.json
│   └── vite.config.ts
├── tests/                            # Unit & API integration tests
├── .github/workflows/ci.yml          # Automated backend & frontend CI
├── docker-compose.yml
└── start.sh                          # Local / Docker / SQLite launcher
```

---

## Testing & CI

`.github/workflows/ci.yml` validates pushes and pull requests across two jobs:

- **Backend checks:** `python -m compileall -q app` and `pytest -q ../tests` (using SQLite in CI without external API keys)
- **Frontend build:** `npm ci` and `npm run build` (`tsc -b && vite build`)

---

## Notes & Limitations

- Local development creates/migrates schema columns automatically via SQLAlchemy startup hooks in `backend/app/main.py`; add Alembic migrations before deploying to production.
- Respect employer website terms, `robots.txt`, and rate limits. Discovery intentionally avoids authenticated portals and anti-bot gates.
- Extracted compensation, PPO status, and eligibility details come from posting text and should always be verified against the original listing before applying.
