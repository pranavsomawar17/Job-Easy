# HireHunt AI

An extensible internship, graduate-role and early-career opportunity discovery platform. This implementation adds a React dashboard, candidate profile/skills/resume APIs, web discovery, public ATS extraction, vacancy verification and candidate-job matching to the original FastAPI/PostgreSQL foundation.

## Implemented in this milestone

1. **Candidate profile APIs** — create/update profile, manage skills, upload PDF/DOCX/TXT resume and extract text.
2. **React UI** — overview, job explorer, company workspace, application tracker, discovery monitor and profile pages.
3. **Company-first vacancy discovery** — every run checks a curated registry of 27 employer career domains (including TCS, Tata Technologies, Tata Elxsi, Tata Motors, Accenture, Infosys, Wipro, Capgemini, Cognizant, HCLTech, Tech Mahindra, LTIMindtree, Persistent Systems, Amazon, Microsoft, Google and others) before broad search. It also searches public ATS hosts such as Workday, SmartRecruiters, Oracle Cloud, SuccessFactors and iCIMS, but attributes ATS results to a target employer only when the employer name/alias appears in the result. LinkedIn, Internshala and other aggregators remain fallback sources.
4. **Vacancy extraction and verification** — public Greenhouse and Lever board APIs where a board URL can be identified; job-specific evidence checks and verification history. HTTP 200 alone is not treated as proof that a vacancy is active.
5. **AI-assisted matching** — weighted skills/domain/education/experience/location/internship-PPO scoring. If `OPENAI_API_KEY` is configured, an LLM adds a conservative fit assessment and explanation. Explicit eligibility conflicts cap the score.
6. **Compensation detection** — classify internships as paid, unpaid, undisclosed or unclear; parse common forms such as `₹15,000/month`, `INR 15k per month`, `Rs. 10,000–20,000` and amounts written next to a stipend label; preserve evidence text. v5 also backfills existing v4 job descriptions on startup. Annual CTC/LPA figures are not treated as monthly stipends. This is evidence-based text extraction, not a guarantee; always inspect the source listing.
7. **India-first discovery** — search India-based cities and remote roles explicitly open to India-based applicants; worldwide-only remote roles are not targeted.
8. **Advanced vacancy filters** — keyword, employment type, domain, location, country, work mode, PPO evidence, hiring status, stipend classification, minimum match score, minimum stipend, verified-active-only and sorting by match/recent/stipend. Country and common filter aliases are normalized (`India`, `IN`, `IND`; `UK`/`United Kingdom`; `onsite`/`on-site`; `AI/ML`/`AI & ML`).
9. **Application tracker** — manually record job applications, update assessment/interview/selected/rejected status, save a candidate-portal status-check URL and notes. It does not automatically read employer decisions or submit applications.
10. **GitHub Actions CI** — `.github/workflows/ci.yml` runs backend compilation/tests and the frontend production build on pushes, pull requests and manual workflow dispatch. It validates pushes; it does not create commits or push code on your behalf.
11. **Manual company workspace** — create custom company folders, assign shortlisted companies to folders and manually set each company's pipeline status to `discovered`, `shortlisted`, `applied`, `accepted` or `rejected`. These statuses are never inferred or changed by the AI.

Application submission is deliberately not automated. The user reviews the vacancy and applies manually.

## AI models, APIs and data providers (current configuration)

This section documents what this version actually calls; it does not imply that every component is an LLM agent.

| Component | Provider / model / API | What it does |
|---|---|---|
| LLM job-fit assessment | **OpenAI Chat Completions API**, model `gpt-4.1-mini` by default (`OPENAI_MODEL` can override it) | Optional assessment of candidate-job fit, matching/missing skills and a short explanation. It contributes 20% of the blended score. |
| Baseline matching | HireHunt's own deterministic Python weighted-scoring function | Always runs when matching is requested; weights skills 30%, domain 20%, education 20%, experience 10%, location 10%, internship/PPO relevance 10%. Eligibility conflicts cap the score. |
| Web search / company discovery | **Tavily Search API** (`https://api.tavily.com/search`, advanced search depth) | Searches the 27-employer official-domain registry and supported public ATS hosts first, then searches profile domains/locations; aggregator results are fallback. Requires `TAVILY_API_KEY`. |
| ATS vacancy feeds | **Greenhouse Job Board API** (`boards-api.greenhouse.io`) and **Lever Postings API** (`api.lever.co`) | Reads public job-board postings when a supported board slug is available. No LLM is used for these API calls. |
| Page extraction and verification | Python `httpx` + BeautifulSoup; Playwright is included as an available dependency for future permitted browser extraction | Extracts vacancy text and checks for job-specific evidence / explicit expiry signals. |
| Backend / storage | FastAPI, SQLAlchemy, PostgreSQL; Redis is included for background-job infrastructure | API, persistence and supporting services. |

**Important:** The official-employer registry is editable in `backend/app/data/company_registry.py`. Add or remove employers there; use their actual company domain and careers URL. The registry does not guarantee that a company has an open internship at the time of a search. `OPENAI_API_KEY` is optional. Without it, matching still runs using the weighted Python scoring function and no OpenAI model is called. With it, the default LLM is `gpt-4.1-mini`, unless `OPENAI_MODEL` is set to another model available to your API account. Tavily is required for live web search; without `TAVILY_API_KEY`, discovery reports `needs_configuration`. Greenhouse and Lever public endpoints are queried directly where a board URL is known.

## GitHub Actions CI

The workflow at `.github/workflows/ci.yml` runs automatically on every branch push and pull request. It checks Python compilation, backend helper/API tests, and the React TypeScript/Vite production build. No API keys or production database secrets are required for the CI checks.

Typical push workflow:

```bash
git add .
git commit -m "Upgrade HireHunt to v5"
git push origin main
```

Open the repository's **Actions** tab on GitHub to see the run and logs.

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
6. Open **Application tracker** to review applications, manually update assessment/interview/selected/rejected status, and save the employer candidate-portal URL used to check your status.\n7. Use the filters in **Discover jobs** to narrow opportunities by role, domain, location, work mode, PPO status, vacancy status, match score, stipend and verification.
8. In **Companies**, create folders (for example `Dream companies`, `Apply this month`, `Pune`, `Remote`) and move companies between them. Set each company's status manually to Shortlisted, Applied, Accepted or Rejected (newly discovered companies remain Discovered until you change them).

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
    "preferred_locations":["India","Pune","Mumbai","Bengaluru","Hyderabad","Remote India"],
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
- `GET/POST /api/v1/company-folders`
- `GET/POST /api/v1/applications`
- `PATCH /api/v1/applications/{application_id}`
- `PATCH /api/v1/companies/{company_id}/pipeline` (manual folder, status and notes)
- `POST /api/v1/companies/{company_id}/watch`
- `POST /api/v1/companies/{company_id}/extract`
- `GET /api/v1/jobs` (supports `q`, `domain`, `location`, `work_mode`, `employment_type`, `ppo_status`, `min_match_score`, `min_stipend`, `max_stipend`, `stipend_status`, `verified_only` and `sort`)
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
- Stipend status is `paid`, `unpaid`, `undisclosed` or `unclear`, based on listing wording. Evidence is stored when a compensation phrase is found. An absent stipend amount is not treated as proof of unpaid work.
- Discovery queries prioritize India-based roles and remote roles explicitly mentioning India eligibility. Location snippets can be incomplete, so check the original posting before applying.
- PPO status is `confirmed`, `indicated` or `unknown` based on source wording. Internship listings do not imply PPO.
- Respect website terms, robots.txt and rate limits. Do not bypass logins, CAPTCHAs or anti-bot controls.
- Matching is an assistive ranking, not a guarantee of eligibility. Check the original listing before applying.

## Development notes

- SQLAlchemy creates tables at API startup for local development. This update creates the `application_tracker` table and additively adds `stipend_status`, `stipend_period` and `stipend_evidence` columns to existing `jobs` tables. Existing company, job, folder and pipeline records are preserved. Add Alembic migrations before production deployments.
- The current discovery run is an on-demand API action. Scheduled recurring discovery and notifications are a follow-up milestone.
- No job applications are submitted automatically. The Application Tracker stores manual status updates and a user-provided candidate-portal link; it cannot automatically detect an employer's approval/rejection decision.
