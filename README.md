# HireHunt AI

An extensible internship, graduate-role and early-career opportunity discovery platform. This implementation adds a React dashboard, candidate profile/skills/resume APIs, web discovery, public ATS extraction, vacancy verification and candidate-job matching to the original FastAPI/PostgreSQL foundation.

## Implemented in this milestone

1. **Candidate profile APIs** — create/update profile, manage skills, upload PDF/DOCX/TXT resume and extract text.
2. **React UI** — overview, job explorer, companies/shortlist, discovery monitor and profile pages.
3. **Company and vacancy discovery** — Tavily search queries derived from profile domains and preferred locations; discovered employers are stored separately from the manual shortlist.
4. **Vacancy extraction and verification** — public Greenhouse and Lever board APIs where a board URL can be identified; job-specific evidence checks and verification history. HTTP 200 alone is not treated as proof that a vacancy is active.
5. **AI-assisted matching** — weighted skills/domain/education/experience/location/internship-PPO scoring. If `OPENAI_API_KEY` is configured, an LLM adds a conservative fit assessment and explanation. Explicit eligibility conflicts cap the score.

Application submission is deliberately not automated. The user reviews the vacancy and applies manually.

## Requirements

- Fedora/Linux
- Python 3.11+
- Node.js 20+
- Docker Engine and Docker Compose plugin
- Tavily API key for live web discovery
- OpenAI API key is optional (weighted matching works without it; LLM assessment is disabled without it)

## 1. Configure environment

From the project root:

```bash
cp .env.example .env
```

Edit `.env` and add:

```env
TAVILY_API_KEY=your_tavily_api_key
OPENAI_API_KEY=your_openai_api_key
```

`OPENAI_API_KEY` is optional. Do not commit `.env` or share API keys. The backend reads the project-root `.env` even when Uvicorn is started from `backend/`.

## 2. Start PostgreSQL and Redis

```bash
docker compose up -d db redis
docker compose ps
```

## 3. Start the backend locally

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

API docs: http://localhost:8000/docs

## 4. Start the React UI locally

In a second terminal, from the project root:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Vite proxies `/api` requests to FastAPI at `localhost:8000`.

## 5. Docker Compose (all services)

From the project root, after creating `.env`:

```bash
docker compose up --build -d
docker compose ps
```

Open the UI at http://localhost:5173 and API docs at http://localhost:8000/docs. The Compose API connects to PostgreSQL through the service hostname `db`; local Uvicorn connects through `localhost` by default.

## 6. Initial setup in the UI

1. Open **My profile** and create your candidate profile directly in the UI.
2. Add your skills in the profile page (for example Python, Java, C, SQL, FastAPI, React, Kotlin, Power BI).
3. Add your target domains, graduation year, CGPA and preferred locations.
4. Open **Discover jobs** and run discovery. Results are saved with their source URLs.
5. Open **Companies** to shortlist employers manually. Discovered companies are not automatically added to your shortlist.
6. Use **Verify listings** and **Recalculate matches** to update vacancy status and fit scores.

Example profile request:

```bash
curl -X POST http://localhost:8000/api/v1/profile \
  -H 'Content-Type: application/json' \
  -d '{
    "full_name":"Candidate",
    "degree":"B.Tech Computer Science",
    "specialization":"AI & Data Analytics",
    "graduation_year":2027,
    "cgpa":8.39,
    "preferred_locations":["India","Remote worldwide","Pune"],
    "preferred_domains":["Software Engineering","Backend Development","AI / ML","Data Analytics","Android Development","Frontend Development"],
    "work_modes":["remote","hybrid","onsite"]
  }'
```

## Main API routes

- `GET/POST /api/v1/profile`
- `GET/POST /api/v1/profile/skills`
- `DELETE /api/v1/profile/skills/{skill_id}`
- `POST /api/v1/profile/resume`
- `GET/POST /api/v1/companies`
- `POST /api/v1/companies/{company_id}/watch`
- `POST /api/v1/companies/{company_id}/extract`
- `GET /api/v1/jobs`
- `POST /api/v1/discovery/run`
- `POST /api/v1/jobs/{job_id}/verify`
- `POST /api/v1/jobs/verify-all`
- `POST /api/v1/matching/run`
- `GET /api/v1/matches`
- `GET /api/v1/agents/runs`

## Discovery and data-quality notes

- Tavily is the live web discovery provider. Without `TAVILY_API_KEY`, discovery returns `needs_configuration`; it does not fabricate jobs.
- Greenhouse and Lever extraction is attempted when a supported public board URL is discovered. Other career sites remain represented by their source URL until a site-specific extractor is added.
- Vacancy verification looks for job-specific text or explicit closed/expired wording. A reachable page alone is not enough. Ambiguous pages remain `uncertain` and need human review.
- PPO status is `confirmed`, `indicated` or `unknown` based on source wording. Internship listings do not imply PPO.
- Respect website terms, robots.txt and rate limits. Do not bypass logins, CAPTCHAs or anti-bot controls.
- Matching is an assistive ranking, not a guarantee of eligibility. Check the original listing before applying.

## Development notes

- SQLAlchemy creates tables at API startup for local development. Add Alembic migrations before production deployments.
- The current discovery run is an on-demand API action. Scheduled recurring discovery and notifications are a follow-up milestone.
- No job applications are submitted automatically; the UI links to the employer's original application page.
# Job-Easy
