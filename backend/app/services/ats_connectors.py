"""Direct public ATS JSON API connectors for authentic company job boards.

Supports Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Recruitee, and Workday CXS.
All postings returned by these connectors are official company-hosted vacancies.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from app.services.extractor import USER_AGENT, india_relevant, parse_datetime_safe

_HTTP_TIMEOUT = 10.0

_ATS_EXCLUDE_TITLE_RE = re.compile(
    r"\b(?:senior|sr\.?|staff|principal|distinguished|fellow|director|vp|vice\s+president|"
    r"head\s+of|manager|architect|lead|tech\s+lead|team\s+lead|mts|smts|lmts|"
    r"member\s+of\s+technical\s+staff|sde\s*[-–]?\s*(?:ii|iii|iv|2|3|4)|"
    r"swe\s*[-–]?\s*(?:ii|iii|iv|2|3|4)|"
    r"(?:software\s+)?engineer\s*[-–]?\s*(?:ii|iii|iv|2|3|4)|"
    r"l[4-7]|e[4-6]|ic[3-6]|recruiter|talent\s+acquisition|account\s+executive|"
    r"sales|bdr|sdr|customer\s+support|technical\s+support|helpdesk|facilities|"
    r"mechanical|electrical|civil|chemical|biotech|pharmac\w*|payroll|legal|counsel|"
    r"finance|accounting|marketing|content\s+writer|talent\s+community|"
    r"talent\s+network|general\s+application|future\s+opportunities|expression\s+of\s+interest)\b",
    re.I,
)
_ATS_EARLY_TECH_RE = re.compile(
    r"\b(?:intern|internship|graduate|trainee|fresher|junior|entry[- ]?level|apprentice|"
    r"software|developer|engineer|sde|swe|analyst|data\s+scien\w*|data\s+analy\w*|"
    r"data\s+engineer\w*|machine\s+learning|ai|ml|backend|back-end|frontend|front-end|"
    r"full\s*stack|android|ios|flutter|cloud|devops|sre|qa|sdet|automation|"
    r"cybersecurity|security|ui/ux|product\s+design\w*|associate)\b",
    re.I,
)


def _clean_html(raw: str | None) -> str:
    if not raw:
        return ""
    return re.sub(r"\s+", " ", BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)).strip()


def _is_fresh_posting(published_at: Any, max_age_days: int = 60) -> bool:
    dt = parse_datetime_safe(published_at)
    if dt is None:
        return True
    from datetime import datetime, timezone
    return (datetime.now(timezone.utc) - dt).days <= max_age_days


def _quick_india_or_early_match(
    title: str,
    location: str,
    text: str = "",
    published_at: Any = None,
) -> bool:
    t = (title or "").strip()
    if not t:
        return False
    if not _is_fresh_posting(published_at):
        return False
    if not india_relevant(location, f"{t} {text}", t):
        return False
    if _ATS_EXCLUDE_TITLE_RE.search(t):
        return False
    return bool(_ATS_EARLY_TECH_RE.search(t))


def detect_ats_from_url(url: str) -> dict[str, str] | None:
    if not url:
        return None
    u = url.strip()
    if m := re.search(r"(?:boards|job-boards)\.greenhouse\.io/([a-z0-9_-]+)", u, re.I):
        return {"provider": "greenhouse", "board": m.group(1)}
    if m := re.search(r"jobs\.lever\.co/([a-z0-9_-]+)", u, re.I):
        return {"provider": "lever", "board": m.group(1)}
    if m := re.search(r"jobs\.ashbyhq\.com/([a-z0-9_.-]+)", u, re.I):
        return {"provider": "ashby", "board": m.group(1)}
    if m := re.search(r"jobs\.smartrecruiters\.com/([a-z0-9_-]+)", u, re.I):
        return {"provider": "smartrecruiters", "board": m.group(1)}
    if m := re.search(r"apply\.workable\.com/([a-z0-9_-]+)", u, re.I):
        return {"provider": "workable", "board": m.group(1)}
    if m := re.search(r"https?://([a-z0-9-]+)\.recruitee\.com", u, re.I):
        return {"provider": "recruitee", "board": m.group(1)}
    if m := re.search(r"https?://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)", u, re.I):
        return {
            "provider": "workday",
            "host": f"{m.group(1)}.{m.group(2)}.myworkdayjobs.com",
            "tenant": m.group(1),
            "board": m.group(3),
        }
    return None


def _fetch_greenhouse(board: str, company_hint: dict | None = None) -> list[dict[str, Any]]:
    resp = httpx.get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true", timeout=_HTTP_TIMEOUT)
    resp.raise_for_status()
    out: list[dict[str, Any]] = []
    for item in resp.json().get("jobs", []):
        title = item.get("title") or ""
        loc = (item.get("location") or {}).get("name") or "Not specified"
        content = _clean_html(item.get("content"))
        published = item.get("updated_at") or item.get("first_published")
        if not _quick_india_or_early_match(title, loc, content, published_at=published):
            continue
        pay_ranges = item.get("pay_input_ranges") or []
        structured_salary = None
        if pay_ranges and isinstance(pay_ranges, list) and isinstance(pay_ranges[0], dict):
            pr = pay_ranges[0]
            structured_salary = {
                "min": pr.get("min_cents", 0) / 100 if pr.get("min_cents") else pr.get("min"),
                "max": pr.get("max_cents", 0) / 100 if pr.get("max_cents") else pr.get("max"),
                "currency": pr.get("currency_type") or "INR",
                "unitText": "YEAR",
            }
        out.append({
            "url": item.get("absolute_url") or f"https://boards.greenhouse.io/{board}/jobs/{item.get('id')}",
            "title": title,
            "content": content,
            "location": loc,
            "published_at": item.get("updated_at") or item.get("first_published"),
            "structured_salary": structured_salary,
            "source_name": "Greenhouse ATS",
            "company_hint": company_hint,
        })
    return out


def _fetch_lever(board: str, company_hint: dict | None = None) -> list[dict[str, Any]]:
    resp = httpx.get(f"https://api.lever.co/v0/postings/{board}?mode=json", timeout=_HTTP_TIMEOUT)
    resp.raise_for_status()
    out: list[dict[str, Any]] = []
    for item in resp.json():
        title = item.get("text") or ""
        cats = item.get("categories") or {}
        loc = cats.get("location") or ", ".join(cats.get("allLocations") or []) or "Not specified"
        lists_text = " ".join(
            f"{lst.get('text', '')}: {_clean_html(lst.get('content', ''))}"
            for lst in (item.get("lists") or [])
            if isinstance(lst, dict)
        )
        content = f"{item.get('descriptionPlain') or ''} {lists_text} {_clean_html(item.get('additional'))}".strip()
        if not _quick_india_or_early_match(title, loc, content, published_at=item.get("createdAt")):
            continue
        out.append({
            "url": item.get("hostedUrl") or item.get("applyUrl"),
            "title": title,
            "content": content,
            "location": loc,
            "workplace": item.get("workplaceType"),
            "employment_type": cats.get("commitment"),
            "published_at": item.get("createdAt"),
            "structured_salary": item.get("salaryRange") if isinstance(item.get("salaryRange"), dict) else None,
            "source_name": "Lever ATS",
            "company_hint": company_hint,
        })
    return out


def _fetch_ashby(board: str, company_hint: dict | None = None) -> list[dict[str, Any]]:
    resp = httpx.get(f"https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true", timeout=_HTTP_TIMEOUT)
    resp.raise_for_status()
    out: list[dict[str, Any]] = []
    for item in resp.json().get("jobs", []):
        title = item.get("title") or ""
        loc = item.get("location") or "Not specified"
        sec_locs = item.get("secondaryLocations") or []
        if sec_locs:
            extra = ", ".join(s.get("location", "") for s in sec_locs if isinstance(s, dict) and s.get("location"))
            if extra:
                loc = f"{loc}; {extra}"
        comp_summary = ""
        comp_obj = item.get("compensation") or {}
        if isinstance(comp_obj, dict):
            comp_summary = comp_obj.get("compensationTierSummary") or comp_obj.get("scrapeableCompensationSalarySummary") or ""
        content = f"{comp_summary} {_clean_html(item.get('descriptionHtml') or item.get('descriptionPlain'))}".strip()
        if not _quick_india_or_early_match(title, loc, content, published_at=item.get("publishedDate")):
            continue
        workplace = "remote" if item.get("isRemote") else item.get("workplaceType")
        structured_salary = None
        summary_comps = comp_obj.get("summaryComponents") if isinstance(comp_obj, dict) else None
        if isinstance(summary_comps, list) and summary_comps:
            sc = summary_comps[0]
            if sc.get("minValue") or sc.get("maxValue"):
                structured_salary = {
                    "min": sc.get("minValue"),
                    "max": sc.get("maxValue"),
                    "currency": sc.get("currencyCode") or "USD",
                    "unitText": sc.get("interval") or "YEAR",
                }
        out.append({
            "url": item.get("jobUrl") or item.get("applyUrl"),
            "title": title,
            "content": content,
            "location": loc,
            "workplace": workplace,
            "employment_type": item.get("employmentType"),
            "published_at": item.get("publishedDate"),
            "structured_salary": structured_salary,
            "source_name": "Ashby ATS",
            "company_hint": company_hint,
        })
    return out


def _fetch_smartrecruiters(board: str, company_hint: dict | None = None) -> list[dict[str, Any]]:
    resp = httpx.get(
        f"https://api.smartrecruiters.com/v1/companies/{board}/postings",
        params={"limit": 100, "country": "in"},
        timeout=_HTTP_TIMEOUT,
    )
    if resp.status_code == 400:
        resp = httpx.get(f"https://api.smartrecruiters.com/v1/companies/{board}/postings?limit=100", timeout=_HTTP_TIMEOUT)
    resp.raise_for_status()
    candidates = []
    for item in resp.json().get("content", []):
        title = item.get("name") or ""
        loc_obj = item.get("location") or {}
        loc = ", ".join(p for p in (loc_obj.get("city"), loc_obj.get("region"), loc_obj.get("country")) if p) or "Not specified"
        if loc_obj.get("remote"):
            loc = f"{loc} (Remote)"
        if _quick_india_or_early_match(title, loc):
            candidates.append((item, loc))

    out: list[dict[str, Any]] = []

    def _detail(entry):
        item, loc = entry
        pid = item.get("id")
        try:
            d = httpx.get(f"https://api.smartrecruiters.com/v1/companies/{board}/postings/{pid}", timeout=10.0)
            d.raise_for_status()
            data = d.json()
            sections = (data.get("jobAd") or {}).get("sections") or {}
            parts = []
            for key in ("companyDescription", "jobDescription", "qualifications", "additionalInformation"):
                sec = sections.get(key)
                if isinstance(sec, dict) and sec.get("text"):
                    parts.append(_clean_html(sec["text"]))
            content = " ".join(parts)
            return {
                "url": data.get("postingUrl") or f"https://jobs.smartrecruiters.com/{board}/{pid}",
                "title": data.get("name") or item.get("name"),
                "content": content,
                "location": loc,
                "employment_type": (data.get("typeOfEmployment") or {}).get("label"),
                "published_at": data.get("releasedDate"),
                "structured_org": (data.get("company") or {}).get("name"),
                "source_name": "SmartRecruiters ATS",
                "company_hint": company_hint,
            }
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        for res in pool.map(_detail, candidates[:15]):
            if res:
                out.append(res)
    return out


def _fetch_workable(board: str, company_hint: dict | None = None) -> list[dict[str, Any]]:
    resp = httpx.post(
        f"https://apply.workable.com/api/v3/accounts/{board}/jobs",
        json={"query": "", "location": [], "department": [], "worktype": [], "remote": []},
        headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
        timeout=_HTTP_TIMEOUT,
    )
    resp.raise_for_status()
    candidates = []
    for item in resp.json().get("results", []):
        title = item.get("title") or ""
        loc_obj = item.get("location") or {}
        loc = ", ".join(p for p in (loc_obj.get("city"), loc_obj.get("region"), loc_obj.get("country")) if p) or ("Remote" if item.get("remote") else "Not specified")
        if _quick_india_or_early_match(title, loc):
            candidates.append((item, loc))

    out: list[dict[str, Any]] = []
    for item, loc in candidates[:12]:
        shortcode = item.get("shortcode")
        content = ""
        try:
            d = httpx.get(f"https://apply.workable.com/api/v2/accounts/{board}/jobs/{shortcode}", timeout=10.0)
            if d.status_code == 200:
                dj = d.json()
                content = " ".join(
                    _clean_html(dj.get(k))
                    for k in ("description", "requirements", "benefits")
                    if dj.get(k)
                )
        except Exception:
            pass
        out.append({
            "url": f"https://apply.workable.com/{board}/j/{shortcode}/",
            "title": item.get("title"),
            "content": content,
            "location": loc,
            "workplace": "remote" if item.get("remote") else item.get("workplace"),
            "employment_type": item.get("type"),
            "published_at": item.get("published"),
            "source_name": "Workable ATS",
            "company_hint": company_hint,
        })
    return out


def _fetch_recruitee(board: str, company_hint: dict | None = None) -> list[dict[str, Any]]:
    resp = httpx.get(f"https://{board}.recruitee.com/api/offers/", timeout=_HTTP_TIMEOUT)
    resp.raise_for_status()
    out: list[dict[str, Any]] = []
    for item in resp.json().get("offers", []):
        title = item.get("title") or ""
        loc = item.get("location") or ", ".join(p for p in (item.get("city"), item.get("country")) if p) or "Not specified"
        content = f"{_clean_html(item.get('description'))} {_clean_html(item.get('requirements'))}".strip()
        if not _quick_india_or_early_match(title, loc, content, published_at=item.get("published_at")):
            continue
        salary = item.get("salary") if isinstance(item.get("salary"), dict) else None
        workplace = "remote" if item.get("remote") else ("hybrid" if item.get("hybrid") else ("onsite" if item.get("on_site") else None))
        out.append({
            "url": item.get("careers_url") or item.get("url"),
            "title": title,
            "content": content,
            "location": loc,
            "workplace": workplace,
            "employment_type": item.get("employment_type_code"),
            "published_at": item.get("published_at"),
            "structured_salary": salary,
            "structured_org": item.get("company_name"),
            "source_name": "Recruitee ATS",
            "company_hint": company_hint,
        })
    return out


def _fetch_workday(cfg: dict[str, str], company_hint: dict | None = None) -> list[dict[str, Any]]:
    host = cfg["host"]
    tenant = cfg["tenant"]
    board = cfg["board"]
    api_url = f"https://{host}/wday/cxs/{tenant}/{board}/jobs"
    headers = {"User-Agent": USER_AGENT, "Content-Type": "application/json", "Accept": "application/json"}

    seen_paths: dict[str, dict] = {}
    for term in ("intern", "graduate", "fresher", "software"):
        try:
            resp = httpx.post(
                api_url,
                json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": term},
                headers=headers,
                timeout=_HTTP_TIMEOUT,
            )
            if resp.status_code != 200:
                continue
            for jp in resp.json().get("jobPostings", []):
                ep = jp.get("externalPath")
                if ep and ep not in seen_paths:
                    seen_paths[ep] = jp
        except Exception:
            continue

    candidates = [
        (ep, jp)
        for ep, jp in seen_paths.items()
        if _quick_india_or_early_match(jp.get("title") or "", jp.get("locationsText") or "")
    ]

    out: list[dict[str, Any]] = []

    def _detail(entry):
        ep, jp = entry
        detail_url = f"https://{host}/wday/cxs/{tenant}/{board}{ep}"
        try:
            r = httpx.get(detail_url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, timeout=10.0)
            r.raise_for_status()
            info = (r.json().get("jobPostingInfo") or {})
            desc = _clean_html(info.get("jobDescription"))
            loc = info.get("location") or jp.get("locationsText") or "Not specified"
            return {
                "url": info.get("externalUrl") or f"https://{host}/en-US/{board}{ep}",
                "title": info.get("title") or jp.get("title"),
                "content": desc,
                "location": loc,
                "workplace": info.get("remoteType"),
                "employment_type": info.get("timeType"),
                "published_at": info.get("startDate"),
                "source_name": "Workday ATS",
                "company_hint": company_hint,
            }
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=5) as pool:
        for res in pool.map(_detail, candidates[:12]):
            if res:
                out.append(res)
    return out


def fetch_ats_board_jobs(cfg: dict[str, str], company_hint: dict | None = None) -> list[dict[str, Any]]:
    provider = (cfg.get("provider") or "").lower()
    board = cfg.get("board") or ""
    try:
        if provider == "greenhouse" and board:
            return _fetch_greenhouse(board, company_hint)
        if provider == "lever" and board:
            return _fetch_lever(board, company_hint)
        if provider == "ashby" and board:
            return _fetch_ashby(board, company_hint)
        if provider == "smartrecruiters" and board:
            return _fetch_smartrecruiters(board, company_hint)
        if provider == "workable" and board:
            return _fetch_workable(board, company_hint)
        if provider == "recruitee" and board:
            return _fetch_recruitee(board, company_hint)
        if provider == "workday" and cfg.get("host") and cfg.get("tenant") and board:
            return _fetch_workday(cfg, company_hint)
    except Exception:
        return []
    return []


def fetch_ats_job_detail(url: str, company_hint: dict | None = None) -> dict[str, Any] | None:
    """When a web search discovers a single ATS job URL, fetch its structured API JSON directly."""
    try:
        if m := re.search(r"(?:boards|job-boards)\.greenhouse\.io/([a-z0-9_-]+)/jobs/(\d+)", url, re.I):
            r = httpx.get(f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}", timeout=10.0)
            r.raise_for_status()
            d = r.json()
            return {
                "url": d.get("absolute_url") or url,
                "title": d.get("title") or "",
                "content": _clean_html(d.get("content")),
                "location": (d.get("location") or {}).get("name") or "Not specified",
                "published_at": d.get("updated_at"),
                "source_name": "Greenhouse ATS",
                "company_hint": company_hint,
            }
        if m := re.search(r"jobs\.lever\.co/([a-z0-9_-]+)/([a-f0-9-]{8,})", url, re.I):
            r = httpx.get(f"https://api.lever.co/v0/postings/{m.group(1)}/{m.group(2)}", timeout=10.0)
            r.raise_for_status()
            d = r.json()
            cats = d.get("categories") or {}
            lists_text = " ".join(
                f"{lst.get('text', '')}: {_clean_html(lst.get('content', ''))}"
                for lst in (d.get("lists") or [])
                if isinstance(lst, dict)
            )
            return {
                "url": d.get("hostedUrl") or url,
                "title": d.get("text") or "",
                "content": f"{d.get('descriptionPlain') or ''} {lists_text}".strip(),
                "location": cats.get("location") or "Not specified",
                "workplace": d.get("workplaceType"),
                "employment_type": cats.get("commitment"),
                "published_at": d.get("createdAt"),
                "structured_salary": d.get("salaryRange") if isinstance(d.get("salaryRange"), dict) else None,
                "source_name": "Lever ATS",
                "company_hint": company_hint,
            }
        if m := re.search(r"jobs\.smartrecruiters\.com/([a-z0-9_-]+)/([a-z0-9-]+)", url, re.I):
            pid = m.group(2).split("-")[0]
            r = httpx.get(f"https://api.smartrecruiters.com/v1/companies/{m.group(1)}/postings/{pid}", timeout=10.0)
            if r.status_code == 200:
                d = r.json()
                loc_obj = d.get("location") or {}
                loc = ", ".join(p for p in (loc_obj.get("city"), loc_obj.get("region"), loc_obj.get("country")) if p) or "Not specified"
                sections = (d.get("jobAd") or {}).get("sections") or {}
                content = " ".join(_clean_html((sections.get(k) or {}).get("text")) for k in ("companyDescription", "jobDescription", "qualifications", "additionalInformation"))
                return {
                    "url": d.get("postingUrl") or url,
                    "title": d.get("name") or "",
                    "content": content,
                    "location": loc,
                    "employment_type": (d.get("typeOfEmployment") or {}).get("label"),
                    "published_at": d.get("releasedDate"),
                    "structured_org": (d.get("company") or {}).get("name"),
                    "source_name": "SmartRecruiters ATS",
                    "company_hint": company_hint,
                }
        if m := re.search(r"https?://([a-z0-9-]+\.wd\d+\.myworkdayjobs\.com)/(?:[a-z]{2}-[A-Z]{2}/)?([A-Za-z0-9_-]+)(/job/.+?)(?:\?|$)", url, re.I):
            host = m.group(1)
            tenant = host.split(".")[0]
            board = m.group(2)
            ext_path = m.group(3)
            r = httpx.get(f"https://{host}/wday/cxs/{tenant}/{board}{ext_path}", headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, timeout=10.0)
            if r.status_code == 200:
                info = (r.json().get("jobPostingInfo") or {})
                return {
                    "url": info.get("externalUrl") or url,
                    "title": info.get("title") or "",
                    "content": _clean_html(info.get("jobDescription")),
                    "location": info.get("location") or "Not specified",
                    "workplace": info.get("remoteType"),
                    "employment_type": info.get("timeType"),
                    "published_at": info.get("startDate"),
                    "source_name": "Workday ATS",
                    "company_hint": company_hint,
                }
    except Exception:
        return None
    return None


def harvest_all_ats_boards(board_entries: list[tuple[dict[str, str], dict | None]], max_workers: int = 10) -> list[dict[str, Any]]:
    """Concurrently harvest open India/early-career postings from multiple ATS boards."""
    results: list[dict[str, Any]] = []
    if not board_entries:
        return results
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {
            pool.submit(fetch_ats_board_jobs, cfg, hint): (cfg, hint)
            for cfg, hint in board_entries
        }
        for future in as_completed(future_map):
            try:
                results.extend(future.result() or [])
            except Exception:
                continue
    return results
