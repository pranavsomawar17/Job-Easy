# HireHunt AI

An India-focused, company-first internship, graduate-role, and early-career opportunity discovery platform built with **FastAPI**, **PostgreSQL**, and **React + TypeScript**.

HireHunt AI prioritizes official company career sites and direct ATS job boards over noisy aggregators, verifies live listings with evidence-based checks, separates monthly stipends from annual CTC (`LPA`), and scores roles against your candidate profile — while keeping every application manual and human-in-the-loop.

---

## Screenshots

### Overview Dashboard
![HireHunt AI Overview Dashboard](docs/screenshots/overview.png)

### Discover Jobs
![HireHunt AI Discover Jobs](docs/screenshots/discover-jobs.png)

---

## Tech Stack

<table>
  <tr>
    <td width="50%" valign="top">
      <b>Frontend</b><br/><br/>
      <img src="https://img.shields.io/badge/React_19-0E2923?style=for-the-badge&logo=react&logoColor=A5EAC5" alt="React 19" />
      <img src="https://img.shields.io/badge/TypeScript-0E2923?style=for-the-badge&logo=typescript&logoColor=A5EAC5" alt="TypeScript" />
      <img src="https://img.shields.io/badge/Vite-0E2923?style=for-the-badge&logo=vite&logoColor=A5EAC5" alt="Vite" />
      <img src="https://img.shields.io/badge/Lucide_Icons-173931?style=for-the-badge&logo=lucide&logoColor=white" alt="Lucide Icons" />
    </td>
    <td width="50%" valign="top">
      <b>Backend</b><br/><br/>
      <img src="https://img.shields.io/badge/Python_3.11+-0E2923?style=for-the-badge&logo=python&logoColor=A5EAC5" alt="Python 3.11+" />
      <img src="https://img.shields.io/badge/FastAPI-0E2923?style=for-the-badge&logo=fastapi&logoColor=A5EAC5" alt="FastAPI" />
      <img src="https://img.shields.io/badge/SQLAlchemy_2-173931?style=for-the-badge&logo=sqlalchemy&logoColor=white" alt="SQLAlchemy 2" />
      <img src="https://img.shields.io/badge/Pydantic_v2-173931?style=for-the-badge&logo=pydantic&logoColor=white" alt="Pydantic v2" />
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <b>Database &amp; Infrastructure</b><br/><br/>
      <img src="https://img.shields.io/badge/PostgreSQL_16-0E2923?style=for-the-badge&logo=postgresql&logoColor=A5EAC5" alt="PostgreSQL 16" />
      <img src="https://img.shields.io/badge/SQLite-173931?style=for-the-badge&logo=sqlite&logoColor=white" alt="SQLite" />
      <img src="https://img.shields.io/badge/Redis_7-0E2923?style=for-the-badge&logo=redis&logoColor=A5EAC5" alt="Redis 7" />
      <img src="https://img.shields.io/badge/Docker-173931?style=for-the-badge&logo=docker&logoColor=white" alt="Docker" />
    </td>
    <td width="50%" valign="top">
      <b>Discovery, Parsing &amp; AI</b><br/><br/>
      <img src="https://img.shields.io/badge/Tavily_Search-0E2923?style=for-the-badge&logo=searchengin&logoColor=A5EAC5" alt="Tavily Search" />
      <img src="https://img.shields.io/badge/OpenAI_(Optional)-173931?style=for-the-badge&logo=openai&logoColor=white" alt="OpenAI Optional" />
      <img src="https://img.shields.io/badge/HTTPX_+_BS4-173931?style=for-the-badge&logo=python&logoColor=white" alt="HTTPX and BeautifulSoup4" />
      <img src="https://img.shields.io/badge/GitHub_Actions-0E2923?style=for-the-badge&logo=githubactions&logoColor=A5EAC5" alt="GitHub Actions" />
    </td>
  </tr>
</table>

---

## How It Works

1. **Company-First & Direct ATS Discovery**
   - Harvests open roles directly from public ATS feeds (**Greenhouse**, **Lever**, **Ashby**, **SmartRecruiters**, **Workable**, **Recruitee**, and **Workday CXS**) and prioritizes a curated registry of **56 target employers** via **Tavily Search**.
   - Bounds 3rd-party job boards to a configurable fallback share (25% default) and runs asynchronously in the background with live progress polling.
2. **Evidence-Based Extraction & Verification**
   - Parses JSON-LD `JobPosting` metadata and live listing HTML behind SSRF and redirect-safety guards.
   - Separates monthly stipends (`paid`, `unpaid`, `undisclosed`, `unclear`) from annual CTC (`LPA`), detects PPO signals (`confirmed`, `indicated`, `unknown`), and verifies active vs. closed postings using page evidence rather than HTTP `200` status alone.
3. **Weighted Candidate Matching**
   - Scores every opportunity deterministically across **Skills (32%)**, **Education (20%)**, **Domain (18%)**, **Location (12%)**, **Experience (10%)**, and **Internship/PPO relevance (8%)**, with skill alias normalization and eligibility conflict caps.
   - Optionally blends in an **OpenAI (`gpt-4.1-mini` default)** fit explanation when `OPENAI_API_KEY` is provided.
4. **Smart Preference Export & Human-in-the-Loop Pipeline**
   - Exports a ranked `.txt` shortlist (`GET /api/v1/jobs/export`) containing direct opening links filtered by minimum good stipend (`₹/mo`), optional annual CTC (`LPA`), preferred cities, and `Remote India` eligibility.
   - Automatically prunes closed, expired, stale, and duplicate postings while keeping company shortlisting, custom folders, and submitted application tracking completely manual — HireHunt AI never auto-submits forms or bypasses logins/CAPTCHAs.

---

## Installation

### Prerequisites

- Linux / macOS
- **Python 3.11+** and **Node.js 20+**
- **Docker & Docker Compose** *(optional — use `--sqlite` to run without Docker)*
- **Tavily API key** (`TAVILY_API_KEY`) for live web discovery *(without it, discovery reports `needs_configuration` instead of fabricating roles)*
- **OpenAI API key** *(optional — weighted matching works without it)*

### 1. Clone and configure environment

```bash
git clone https://github.com/pranavsomawar17/Job-Easy.git
cd Job-Easy
cp .env.example .env
```

Edit `.env` in the repository root and add your keys (never commit `.env`):

```env
TAVILY_API_KEY=your_tavily_api_key
OPENAI_API_KEY=your_openai_api_key
OPENAI_MODEL=gpt-4.1-mini
DATABASE_URL=postgresql+psycopg://hirehunt:hirehunt_dev_password@localhost:5432/hirehunt
REDIS_URL=redis://localhost:6379/0
CORS_ORIGINS=http://localhost:5173
```

### 2. Start the application

```bash
./start.sh
```

Available launcher modes:
- `./start.sh` — starts PostgreSQL & Redis in Docker, FastAPI backend (`:8000`), and Vite UI (`:5173`)
- `./start.sh --docker` — builds and runs all services (`db`, `redis`, `api`, `frontend`) via Docker Compose
- `./start.sh --sqlite` — runs backend and frontend locally using SQLite (`hirehunt.db`) without Docker
- `./start.sh --stop` — stops local processes and Docker Compose services

Open **UI:** `http://localhost:5173` · **API Docs:** `http://localhost:8000/docs`

<details>
<summary>Manual setup (without start.sh)</summary>

1. Start databases: `docker compose up -d db redis`
2. Backend:
   ```bash
   cd backend
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
   ```
3. Frontend:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```

</details>

---

## How to Use

1. **Set up your profile (`My profile`):** Enter your degree, graduation year, CGPA, preferred locations/domains, technical skills, and upload your resume (`.pdf`, `.docx`, or `.txt`, up to 8 MB).
2. **Run discovery (`Overview` or `Discover jobs`):** Click **Run discovery** to pull official company roles, direct ATS openings, and bounded fallback listings, then review the breakdown in **Discovery runs**.
3. **Filter, clean & export (`Discover jobs`):** Filter by source tier (`Official & ATS only`), employment type, domain, location (`India`/`IN`/`IND`), work mode, PPO status, stipend/CTC thresholds, and minimum match score; click **Clean old jobs**, **Verify listings**, or **Smart export (.txt)** to download a ranked `.txt` shortlist with direct job links tailored to your stipend and location preferences.
4. **Organize employers (`Companies`):** Add target companies, group them into custom folders, fetch public ATS openings, and update statuses manually (`discovered`, `shortlisted`, `applied`, `accepted`, `rejected`).
5. **Track applications (`Application tracker`):** Click **I applied · Track** on any job card (or log external applications manually) to track stages (`saved`, `applied`, `assessment`, `interview`, `selected`, `rejected`, `withdrawn`), candidate-portal links, and notes.

---

> **Note:** Respect employer website terms, `robots.txt`, and rate limits. Always confirm compensation, eligibility, and vacancy status on the original employer listing before applying.
