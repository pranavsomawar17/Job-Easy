import { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  ArrowUpRight,
  Bell,
  BriefcaseBusiness,
  Building2,
  CheckCircle2,
  ChevronRight,
  CircleHelp,
  ClipboardList,
  Download,
  FileSearch,
  LayoutDashboard,
  Plus,
  Radar,
  RefreshCw,
  Settings,
  Sparkles,
  Target,
  Trash2,
  Upload,
  UserRound,
  X,
} from 'lucide-react';

type Job = {
  id: number;
  company_id: number;
  company_name?: string;
  title: string;
  description?: string;
  domain?: string;
  location?: string;
  work_mode?: string | null;
  employment_type: string;
  experience_level?: string | null;
  eligibility?: Record<string, any>;
  ppo_status: string;
  hiring_status: string;
  application_url?: string;
  required_skills: string[];
  match_score?: number;
  match_explanation?: string;
  last_verified_at?: string | null;
  stipend_max?: number | null;
  stipend_min?: number | null;
  currency?: string | null;
  stipend_status?: string;
  stipend_period?: string | null;
  stipend_evidence?: string | null;
  ctc_min?: number | null;
  ctc_max?: number | null;
  ctc_currency?: string | null;
  ctc_evidence?: string | null;
  compensation_type?: string | null;
  source_tier?: string | null;
  relevance_score?: number | null;
  duration?: string | null;
  country?: string | null;
  source_name?: string | null;
};

type Company = {
  id: number;
  name: string;
  website?: string;
  careers_url?: string;
  industry?: string;
  headquarters?: string;
  is_watched: boolean;
  folder_id: number | null;
  folder_name?: string | null;
  pipeline_status: 'discovered' | 'shortlisted' | 'applied' | 'accepted' | 'rejected';
  notes?: string | null;
};

type Folder = { id: number; name: string };

type TrackedApplication = {
  id: number;
  job_id: number | null;
  company_name: string;
  job_title: string;
  application_url?: string | null;
  status: string;
  applied_at?: string | null;
  status_check_url?: string | null;
  notes?: string | null;
};

type Profile = {
  id: number;
  full_name: string;
  degree?: string;
  specialization?: string;
  graduation_year?: number | null;
  cgpa?: number | null;
  preferred_locations: string[];
  preferred_domains: string[];
  work_modes: string[];
};

const api = async (path: string, init?: RequestInit) => {
  const r = await fetch(`/api/v1${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...(init?.headers || {}),
    },
  });
  if (!r.ok) throw new Error((await r.text()).slice(0, 350));
  return r.json();
};

const nav = [
  ['Overview', LayoutDashboard],
  ['Discover jobs', BriefcaseBusiness],
  ['Companies', Building2],
  ['Application tracker', ClipboardList],
  ['Discovery runs', Radar],
  ['My profile', UserRound],
] as const;

export const safeHref = (url?: string | null): string | undefined => {
  const trimmed = (url || '').trim();
  if (!trimmed) return undefined;
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.href : undefined;
  } catch {
    return undefined;
  }
};

export const hasWord = (text: string, term: string): boolean => {
  const escaped = term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return new RegExp(`\\b${escaped}\\b`, 'i').test(text);
};

export const normalizeFilter = (value: string): string => {
  const raw = value.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const aliases: Record<string, string> = {
    in: 'india',
    ind: 'india',
    bharat: 'india',
    us: 'united states',
    usa: 'united states',
    uk: 'united kingdom',
    gb: 'united kingdom',
    blr: 'bengaluru',
    bangalore: 'bengaluru',
    bombay: 'mumbai',
    gurgaon: 'gurugram',
    noida: 'noida',
    'ai ml': 'artificial intelligence machine learning',
    'ai ml engineer': 'artificial intelligence machine learning',
    onsite: 'on site',
    wfh: 'remote',
    'work from home': 'remote',
    'hybrid work': 'hybrid',
  };
  return aliases[raw] || raw;
};

export const flexibleMatch = (haystack: string, needle: string): boolean => {
  if (!needle.trim()) return true;
  const h = normalizeFilter(haystack);
  const n = normalizeFilter(needle);
  const countryAliases: Record<string, string[]> = {
    india: [
      'india', 'in', 'ind', 'bharat', 'pune', 'mumbai', 'bengaluru', 'bangalore',
      'hyderabad', 'delhi', 'gurugram', 'gurgaon', 'noida', 'chennai', 'kolkata',
      'ahmedabad', 'jaipur', 'kochi', 'indore', 'nagpur',
    ],
    'united states': ['united states', 'usa', 'us', 'u s'],
    'united kingdom': ['united kingdom', 'uk', 'gb', 'london'],
  };
  if (countryAliases[n]) {
    return countryAliases[n].some((a) => hasWord(h, a));
  }
  if (h.includes(n)) return true;
  return n.split(' ').filter(Boolean).every((token) => h.includes(token));
};

export const isIndiaOpportunity = (j: Pick<Job, 'location' | 'description' | 'country'>): boolean => {
  const loc = (j.location || '').toLowerCase();
  const desc = (j.description || '').toLowerCase();
  const country = normalizeFilter(j.country || '');
  const foreign = [
    'united states', 'usa', 'united kingdom', 'uk', 'canada', 'australia', 'germany',
    'france', 'singapore', 'ireland', 'netherlands', 'switzerland', 'poland', 'uae',
    'dubai', 'london', 'toronto', 'sydney', 'berlin', 'new york', 'california',
  ];
  if (foreign.some((x) => hasWord(loc, x)) && !hasWord(loc, 'india')) return false;
  if (['remote', 'work from home', 'anywhere', 'not specified'].some((x) => loc.includes(x))) {
    return (
      ['india', 'indian residents', 'based in india', 'within india'].some((x) => hasWord(desc, x)) ||
      hasWord(loc, 'india') ||
      country === 'india'
    );
  }
  return (
    [
      'india', 'pune', 'mumbai', 'bengaluru', 'bangalore', 'hyderabad', 'delhi',
      'gurugram', 'gurgaon', 'noida', 'chennai', 'kolkata', 'ahmedabad', 'jaipur',
      'kochi', 'indore', 'nagpur',
    ].some((x) => hasWord(loc, x)) ||
    ['india', 'in', 'ind', 'bharat'].includes(country)
  );
};

export const isRunActiveStatus = (status?: string | null): boolean => status === 'queued' || status === 'running';

export default function App() {
  const [profileDraft, setProfileDraft] = useState<Omit<Profile, 'id'>>({
    full_name: '',
    degree: 'B.Tech Computer Science',
    specialization: 'AI & Data Analytics',
    graduation_year: null,
    cgpa: 8.39,
    preferred_locations: ['India', 'Pune', 'Mumbai', 'Bengaluru', 'Hyderabad', 'Remote India'],
    preferred_domains: [
      'Software Engineering',
      'Backend Development',
      'AI / ML',
      'Data Analytics',
      'Android Development',
      'Frontend Development',
    ],
    work_modes: ['remote', 'hybrid', 'onsite'],
  });
  const [page, setPage] = useState('Overview');
  const [statScope, setStatScope] = useState<'official' | 'matches'>('official');
  const [runTab, setRunTab] = useState<'all' | 'completed' | 'alerts'>('all');
  const [jobs, setJobs] = useState<Job[]>([]);
  const [applications, setApplications] = useState<TrackedApplication[]>([]);
  const [companies, setCompanies] = useState<Company[]>([]);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [skills, setSkills] = useState<any[]>([]);
  const [matches, setMatches] = useState<any[]>([]);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const [query, setQuery] = useState('');
  const [skill, setSkill] = useState('');
  const [companyName, setCompanyName] = useState('');
  const [companyCareers, setCompanyCareers] = useState('');
  const [filter, setFilter] = useState('all');
  const [domainFilter, setDomainFilter] = useState('');
  const [locationFilter, setLocationFilter] = useState('');
  const [countryFilter, setCountryFilter] = useState('');
  const [workModeFilter, setWorkModeFilter] = useState('');
  const [ppoFilter, setPpoFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [stipendStatusFilter, setStipendStatusFilter] = useState('');
  const [sourceTierFilter, setSourceTierFilter] = useState('');
  const [includeThirdParty, setIncludeThirdParty] = useState(true);
  const [minScore, setMinScore] = useState('');
  const [minStipend, setMinStipend] = useState('');
  const [minCtcLpa, setMinCtcLpa] = useState('');
  const [verifiedOnly, setVerifiedOnly] = useState(false);
  const [sortBy, setSortBy] = useState('match');
  const [folderName, setFolderName] = useState('');
  const [companyFolderFilter, setCompanyFolderFilter] = useState('all');
  const [companyStatusFilter, setCompanyStatusFilter] = useState('all');
  const [manualCompany, setManualCompany] = useState('');
  const [manualRole, setManualRole] = useState('');
  const [manualApplyUrl, setManualApplyUrl] = useState('');
  const [manualStatusUrl, setManualStatusUrl] = useState('');
  const [exportOpen, setExportOpen] = useState(false);
  const [exportLocations, setExportLocations] = useState('');
  const [exportMinStipend, setExportMinStipend] = useState('15000');
  const [exportMinCtcLpa, setExportMinCtcLpa] = useState('');
  const [exportLimit, setExportLimit] = useState('50');
  const [exportStrictLoc, setExportStrictLoc] = useState(true);
  const [exportIncludeRemote, setExportIncludeRemote] = useState(true);
  const [exportOfficialOnly, setExportOfficialOnly] = useState(false);
  const [exportIncludeUndisclosed, setExportIncludeUndisclosed] = useState(false);

  const load = async () => {
    try {
      const [j, c, r, f, apps] = await Promise.all([
        api('/jobs?limit=500'),
        api('/companies'),
        api('/agents/runs'),
        api('/company-folders'),
        api('/applications'),
      ]);
      setJobs(j);
      setCompanies(c);
      setRuns(r);
      setFolders(f);
      setApplications(apps);
      try {
        const p = await api('/profile');
        setProfile(p);
        setExportLocations((prev) => prev || (p?.preferred_locations || []).join(', '));
        const [s, m] = await Promise.all([api('/profile/skills'), api('/matches')]);
        setSkills(s);
        setMatches(m);
      } catch {
        setProfile(null);
      }
    } catch (e: any) {
      setNotice(`Backend connection: ${e.message}`);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const act = async (label: string, fn: () => Promise<any>) => {
    setBusy(true);
    setNotice('');
    try {
      const v = await fn();
      setNotice(typeof v?.message === 'string' ? v.message : `${label} completed.`);
      await load();
    } catch (e: any) {
      setNotice(e.message);
    } finally {
      setBusy(false);
    }
  };

  const runDiscovery = () =>
    act('Discovery', async () => {
      const start = await api('/discovery/run', {
        method: 'POST',
        body: JSON.stringify({
          query: query || null,
          max_results: 25,
          include_third_party: includeThirdParty,
          max_third_party_ratio: 0.25,
          async_run: true,
        }),
      });
      if (!isRunActiveStatus(start?.status) || start?.run_id == null) {
        return start;
      }

      setNotice(start.message || `Discovery run #${start.run_id} queued...`);
      const deadline = Date.now() + 240_000;
      let pollErrors = 0;

      while (Date.now() < deadline) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        try {
          const latestRuns = await api('/agents/runs');
          pollErrors = 0;
          const matched = Array.isArray(latestRuns)
            ? latestRuns.find((r: any) => r.id === start.run_id)
            : undefined;
          if (!matched) continue;
          if (matched.status === 'running') {
            setNotice(`Discovery run #${start.run_id} running...`);
          }
          if (!isRunActiveStatus(matched.status)) {
            if (matched.status === 'needs_configuration' || matched.status === 'failed') {
              return {
                message:
                  matched.error_message ||
                  `Discovery run #${start.run_id} ended with status ${matched.status}.`,
              };
            }
            const meta = matched.metadata_json || {};
            const official = Number(meta.official_jobs || 0);
            const ats = Number(meta.ats_jobs || 0);
            const agg = Number(meta.aggregator_jobs || 0);
            const total = Number(matched.items_found || 0);
            const pruned = Number(meta.pruned_old_jobs || 0);
            const prunedMsg = pruned ? ` Pruned ${pruned} old listing(s).` : '';
            const warning = meta.search_errors ? ` (${meta.search_errors} search requests failed)` : '';
            return {
              message: `Discovery completed (${total} new roles: ${official} official, ${ats} ATS, ${agg} 3rd-party).${prunedMsg}${warning}`,
            };
          }
        } catch (err: any) {
          pollErrors += 1;
          if (pollErrors > 3) {
            throw err;
          }
        }
      }

      return {
        message: `Discovery run #${start.run_id} is still running in the background. Check Discovery runs for updates.`,
      };
    });
  const runMatch = () => act('Matching', () => api('/matching/run', { method: 'POST' }));
  const verify = () => act('Verification', () => api('/jobs/verify-all?limit=30', { method: 'POST' }));
  const reExtract = () => act('Field extraction', () => api('/jobs/re-extract?fetch_live=true', { method: 'POST' }));
  const cleanupOldJobs = () => act('Job cleanup', () => api('/jobs/cleanup', { method: 'POST' }));

  const downloadSmartExport = async () => {
    setBusy(true);
    setNotice('');
    try {
      const params = new URLSearchParams();
      const effectiveLocs = (exportLocations || locationFilter).trim();
      if (effectiveLocs) params.set('preferred_locations', effectiveLocs);
      params.set('min_stipend', String(Math.max(0, Number(exportMinStipend || 0))));
      if (exportMinCtcLpa.trim()) {
        params.set('min_ctc', String(Math.round(Number(exportMinCtcLpa) * 100000)));
      }
      params.set('strict_location', String(exportStrictLoc));
      params.set('include_remote', String(exportIncludeRemote));
      params.set('include_undisclosed', String(exportIncludeUndisclosed));
      params.set('official_only', String(exportOfficialOnly || sourceTierFilter === 'official_only'));
      params.set('limit', String(Math.min(200, Math.max(1, Number(exportLimit || 50)))));
      if (filter !== 'all') params.set('employment_type', filter);
      if (workModeFilter) params.set('work_mode', workModeFilter);
      if (query.trim()) params.set('q', query.trim());

      const resp = await fetch(`/api/v1/jobs/export?${params.toString()}`);
      if (!resp.ok) throw new Error((await resp.text()).slice(0, 350));
      const text = await resp.text();
      const count = Number(resp.headers.get('X-Export-Count') || '0');
      const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
      const href = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = href;
      a.download = 'hirehunt-smart-export.txt';
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(href);
      setNotice(
        count > 0
          ? `Exported ${count} preference-ranked job listing(s) with opening links to hirehunt-smart-export.txt.`
          : 'No open listings matched your export thresholds — try lowering min stipend or disabling strict location.'
      );
    } catch (e: any) {
      setNotice(`Export failed: ${e.message}`);
    } finally {
      setBusy(false);
    }
  };

  const addSkill = () => {
    if (!skill.trim()) return;
    act('Skill added', () =>
      api('/profile/skills', { method: 'POST', body: JSON.stringify({ name: skill, proficiency: 'intermediate' }) })
    );
    setSkill('');
  };
  const saveProfile = () => {
    if (!profile) return;
    act('Profile saved', () => api('/profile', { method: 'POST', body: JSON.stringify({ ...profile }) }));
  };
  const createProfile = () =>
    act('Profile created', () => api('/profile', { method: 'POST', body: JSON.stringify(profileDraft) }));

  const addCompany = () => {
    if (!companyName.trim()) return;
    act('Company added', () =>
      api('/companies', { method: 'POST', body: JSON.stringify({ name: companyName, careers_url: companyCareers || null }) })
    );
    setCompanyName('');
    setCompanyCareers('');
  };
  const createFolder = () => {
    if (!folderName.trim()) return;
    act('Folder created', () => api('/company-folders', { method: 'POST', body: JSON.stringify({ name: folderName }) }));
    setFolderName('');
  };
  const updateCompany = (c: Company, changes: Partial<Company>) =>
    act('Company pipeline updated', () =>
      api(`/companies/${c.id}/pipeline`, {
        method: 'PATCH',
        body: JSON.stringify({
          folder_id: changes.folder_id === undefined ? c.folder_id : changes.folder_id,
          status: changes.pipeline_status || c.pipeline_status,
          notes: changes.notes === undefined ? c.notes : changes.notes,
        }),
      })
    );

  const trackApplication = (j: Job) =>
    act('Application added', () =>
      api('/applications', { method: 'POST', body: JSON.stringify({ job_id: j.id, status: 'applied', applied_at: new Date().toISOString() }) })
    );
  const addManualApplication = () => {
    if (!manualCompany.trim() || !manualRole.trim()) return;
    act('Application added', () =>
      api('/applications', {
        method: 'POST',
        body: JSON.stringify({
          company_name: manualCompany,
          job_title: manualRole,
          application_url: manualApplyUrl || null,
          status_check_url: manualStatusUrl || null,
          status: 'applied',
          applied_at: new Date().toISOString(),
        }),
      })
    );
    setManualCompany('');
    setManualRole('');
    setManualApplyUrl('');
    setManualStatusUrl('');
  };
  const saveApplication = (a: TrackedApplication) =>
    act('Application updated', () =>
      api(`/applications/${a.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          status: a.status,
          applied_at: a.applied_at || null,
          status_check_url: a.status_check_url || null,
          notes: a.notes || null,
        }),
      })
    );
  const editApplication = (id: number, changes: Partial<TrackedApplication>) =>
    setApplications((prev) => prev.map((a) => (a.id === id ? { ...a, ...changes } : a)));

  const formatLpa = (val: number, cur?: string | null) => {
    const c = cur || 'INR';
    if (c === 'INR') {
      const lpa = val / 100000;
      return `₹${Number.isInteger(lpa) ? lpa : lpa.toFixed(1)}L`;
    }
    return `${c} ${val >= 1000 ? `${Math.round(val / 1000)}k` : val}`;
  };

  const ctcLabel = (j: Job) => {
    if (j.ctc_min == null) return null;
    const minStr = formatLpa(j.ctc_min, j.ctc_currency);
    const maxStr = j.ctc_max != null && j.ctc_max !== j.ctc_min ? `–${formatLpa(j.ctc_max, j.ctc_currency)}` : '';
    return `CTC ${minStr}${maxStr}/yr`;
  };

  const stipendLabel = (j: Job) => {
    if (j.stipend_status === 'paid') {
      if (j.stipend_min != null) {
        const period =
          j.stipend_period === 'one_time'
            ? '/total'
            : j.stipend_period === 'yearly'
              ? '/year'
              : j.stipend_period === 'weekly'
                ? '/week'
                : '/month';
        return `${j.currency || 'INR'} ${j.stipend_min.toLocaleString()}${
          j.stipend_max != null && j.stipend_max !== j.stipend_min ? `–${j.stipend_max.toLocaleString()}` : ''
        }${j.stipend_period ? period : ''}`;
      }
      if (j.ctc_min != null) return null;
      return 'Paid · amount undisclosed';
    }
    if (j.stipend_status === 'unpaid') return 'Unpaid';
    if (j.stipend_status === 'unclear') return 'Compensation unclear';
    return j.ctc_min != null ? null : 'Not disclosed';
  };

  const sourceBadge = (j: Job) => {
    if (j.source_tier === 'official_company') return { label: 'Official Website', cls: 'tier-official' };
    if (j.source_tier === 'company_ats') return { label: j.source_name || 'Company ATS', cls: 'tier-ats' };
    if (j.source_tier === 'third_party') return { label: '3rd Party', cls: 'tier-third' };
    return null;
  };

  const visibleJobs = useMemo(
    () =>
      jobs
        .filter(isIndiaOpportunity)
        .filter((j) => filter === 'all' || j.employment_type === filter)
        .filter((j) => `${j.title} ${j.company_name} ${j.location} ${j.description || ''}`.toLowerCase().includes(query.toLowerCase()))
        .filter((j) => !domainFilter || flexibleMatch(`${j.domain || ''} ${j.title}`, domainFilter))
        .filter((j) => flexibleMatch(j.location || '', locationFilter) || (normalizeFilter(locationFilter) === 'india' && normalizeFilter(j.country || '') === 'india'))
        .filter((j) => !countryFilter || flexibleMatch(`${j.country || ''} ${j.location || ''}`, countryFilter))
        .filter((j) => !workModeFilter || normalizeFilter(j.work_mode || '') === normalizeFilter(workModeFilter))
        .filter((j) => !ppoFilter || normalizeFilter(j.ppo_status) === normalizeFilter(ppoFilter))
        .filter((j) => !statusFilter || normalizeFilter(j.hiring_status) === normalizeFilter(statusFilter))
        .filter((j) => !stipendStatusFilter || normalizeFilter(j.stipend_status || 'undisclosed') === normalizeFilter(stipendStatusFilter))
        .filter((j) => {
          if (!sourceTierFilter) return true;
          if (sourceTierFilter === 'official_only') return j.source_tier === 'official_company' || j.source_tier === 'company_ats';
          return j.source_tier === sourceTierFilter;
        })
        .filter((j) => minScore === '' || (j.match_score ?? -1) >= Number(minScore))
        .filter((j) => minStipend === '' || (j.currency === 'INR' && (Number(j.stipend_max) || 0) >= Number(minStipend)))
        .filter((j) => minCtcLpa === '' || (j.ctc_currency === 'INR' && (Number(j.ctc_max) || 0) >= Number(minCtcLpa) * 100000))
        .filter((j) => !verifiedOnly || (j.hiring_status === 'active' && !!j.last_verified_at))
        .sort((a, b) =>
          sortBy === 'match'
            ? (b.match_score ?? -1) - (a.match_score ?? -1) || (b.relevance_score ?? -1) - (a.relevance_score ?? -1)
            : sortBy === 'relevance'
              ? (b.relevance_score ?? -1) - (a.relevance_score ?? -1)
              : sortBy === 'stipend'
                ? (Number(b.stipend_max) || 0) - (Number(a.stipend_max) || 0)
                : sortBy === 'ctc'
                  ? (Number(b.ctc_max) || 0) - (Number(a.ctc_max) || 0)
                  : b.id - a.id
        ),
    [
      jobs, filter, query, domainFilter, locationFilter, countryFilter, workModeFilter,
      ppoFilter, statusFilter, stipendStatusFilter, sourceTierFilter, minScore,
      minStipend, minCtcLpa, verifiedOnly, sortBy,
    ]
  );

  const overviewStats = useMemo(() => {
    const officialSite = jobs.filter((j) => j.source_tier === 'official_company').length;
    const atsBoard = jobs.filter((j) => j.source_tier === 'company_ats').length;
    const thirdParty = jobs.filter((j) => j.source_tier === 'third_party').length;
    const officialTotal = officialSite + atsBoard;
    const strongMatches = matches.filter((m) => m.score >= 70).length;
    const verifiedActive = jobs.filter((j) => j.hiring_status === 'active' && !!j.last_verified_at).length;
    const paid = jobs.filter((j) => j.stipend_status === 'paid').length;
    const undisclosed = jobs.filter((j) => !j.stipend_status || j.stipend_status === 'undisclosed').length;
    const otherComp = Math.max(0, jobs.length - paid - undisclosed);
    const maxSource = Math.max(officialSite, atsBoard, thirdParty, 1);
    return {
      officialSite,
      atsBoard,
      thirdParty,
      officialTotal,
      strongMatches,
      verifiedActive,
      paid,
      undisclosed,
      otherComp,
      maxSource,
    };
  }, [jobs, matches]);

  const visibleRailRuns = useMemo(() => {
    if (runTab === 'completed') return runs.filter((r) => r.status === 'completed');
    if (runTab === 'alerts') return runs.filter((r) => r.status === 'failed' || r.status === 'needs_configuration');
    return runs;
  }, [runs, runTab]);

  const hasRunAlerts = useMemo(
    () => runs.some((r) => r.status === 'failed' || r.status === 'needs_configuration'),
    [runs]
  );

  const visibleCompanies = useMemo(
    () =>
      companies
        .filter((c) => companyFolderFilter === 'all' || (companyFolderFilter === 'none' ? c.folder_id == null : c.folder_id === Number(companyFolderFilter)))
        .filter((c) => companyStatusFilter === 'all' || c.pipeline_status === companyStatusFilter),
    [companies, companyFolderFilter, companyStatusFilter]
  );

  const clearJobFilters = () => {
    setQuery('');
    setFilter('all');
    setDomainFilter('');
    setLocationFilter('');
    setCountryFilter('');
    setWorkModeFilter('');
    setPpoFilter('');
    setStatusFilter('');
    setStipendStatusFilter('');
    setSourceTierFilter('');
    setMinScore('');
    setMinStipend('');
    setMinCtcLpa('');
    setVerifiedOnly(false);
    setSortBy('match');
  };

  const renderProfileFields = (
    values: Omit<Profile, 'id'>,
    onChange: (next: Omit<Profile, 'id'>) => void
  ) => (
    <div className="form-grid">
      <label>
        Full name
        <input
          value={values.full_name}
          onChange={(e) => onChange({ ...values, full_name: e.target.value })}
          placeholder="Your name"
        />
      </label>
      <label>
        Degree
        <input
          value={values.degree || ''}
          onChange={(e) => onChange({ ...values, degree: e.target.value })}
        />
      </label>
      <label>
        Specialization
        <input
          value={values.specialization || ''}
          onChange={(e) => onChange({ ...values, specialization: e.target.value })}
        />
      </label>
      <label>
        Graduation year
        <input
          type="number"
          value={values.graduation_year || ''}
          onChange={(e) =>
            onChange({
              ...values,
              graduation_year: e.target.value ? Number(e.target.value) : null,
            })
          }
        />
      </label>
      <label>
        CGPA (out of 10)
        <input
          type="number"
          step="0.01"
          value={values.cgpa ?? ''}
          onChange={(e) =>
            onChange({
              ...values,
              cgpa: e.target.value ? Number(e.target.value) : null,
            })
          }
        />
      </label>
      <label>
        Preferred locations
        <input
          value={(values.preferred_locations || []).join(', ')}
          onChange={(e) =>
            onChange({
              ...values,
              preferred_locations: e.target.value
                .split(',')
                .map((x) => x.trim())
                .filter(Boolean),
            })
          }
        />
      </label>
      <label className="wide">
        Target domains
        <input
          value={(values.preferred_domains || []).join(', ')}
          onChange={(e) =>
            onChange({
              ...values,
              preferred_domains: e.target.value
                .split(',')
                .map((x) => x.trim())
                .filter(Boolean),
            })
          }
        />
      </label>
    </div>
  );

  const jobCard = (j: Job) => {
    const sLabel = stipendLabel(j);
    const cLabel = ctcLabel(j);
    const badge = sourceBadge(j);
    const jobHref = safeHref(j.application_url);
    const compEvidence = j.ctc_evidence && j.ctc_evidence !== j.stipend_evidence
      ? `${j.stipend_evidence ? j.stipend_evidence + ' · ' : ''}${j.ctc_evidence}`
      : (j.stipend_evidence || j.ctc_evidence);

    return (
      <article className="job-card" key={j.id}>
        <div className="job-main">
          <div className="company-mark">{(j.company_name || 'H').slice(0, 1).toUpperCase()}</div>
          <div className="job-title">
            <h3>{j.title}</h3>
            <p>
              {j.company_name || 'Company'} <span>·</span> {j.location || 'Location not specified'}
              {j.work_mode && (
                <>
                  <span>·</span> {j.work_mode}
                </>
              )}
              {j.domain && (
                <>
                  <span>·</span> {j.domain}
                </>
              )}
            </p>
          </div>
          <div className={`job-score ${(j.match_score ?? 0) >= 70 ? 'high' : ''}`}>
            <strong>
              {j.match_score ?? '—'}
              {j.match_score != null ? '%' : ''}
            </strong>
            <small>match</small>
          </div>
        </div>
        <div className="job-meta">
          {badge && <span className={`source-tier ${badge.cls}`}>{badge.label}</span>}
          <span>{j.employment_type.replace('_', ' ')}</span>
          {j.experience_level &&
            j.experience_level.toLowerCase() !== j.employment_type.toLowerCase() && (
              <span>{j.experience_level}</span>
            )}
          {j.duration && <span>{j.duration}</span>}
          <span className={`status ${j.hiring_status}`}>{j.hiring_status.replace(/_/g, ' ')}</span>
          <span>PPO: {j.ppo_status}</span>
          {sLabel && <span className={`stipend-pill ${j.stipend_status || 'undisclosed'}`}>{sLabel}</span>}
          {cLabel && <span className="stipend-pill ctc">{cLabel}</span>}
        </div>
        {j.required_skills && j.required_skills.length > 0 && (
          <div className="job-skills">
            {j.required_skills.slice(0, 6).map((sk) => (
              <span key={sk}>{sk}</span>
            ))}
          </div>
        )}
        {compEvidence && <p className="stipend-evidence">Compensation evidence: {compEvidence}</p>}
        <div className="job-actions">
          <button
            className="ghost"
            disabled={applications.some((a) => a.job_id === j.id)}
            onClick={() => trackApplication(j)}
          >
            {applications.some((a) => a.job_id === j.id) ? 'In tracker' : 'I applied · Track'}
          </button>
          <button className="ghost" onClick={() => act('Verification', () => api(`/jobs/${j.id}/verify`, { method: 'POST' }))}>
            Verify vacancy
          </button>
          {jobHref && (
            <a className="link-btn" href={jobHref} target="_blank" rel="noopener noreferrer">
              View vacancy <ArrowUpRight size={14} />
            </a>
          )}
        </div>
      </article>
    );
  };

  const statNumerator = statScope === 'official' ? overviewStats.officialTotal : overviewStats.strongMatches;
  const statDenominator = Math.max(jobs.length, 1);
  const filledTicks = Math.min(20, Math.round((statNumerator / statDenominator) * 20));
  const compDenominator = Math.max(jobs.length, 1);
  const paidPct = Math.round((overviewStats.paid / compDenominator) * 100);
  const undisclosedPct = Math.round((overviewStats.undisclosed / compDenominator) * 100);
  const otherPct = Math.max(0, 100 - paidPct - undisclosedPct);
  const isErrorNotice = /failed|error|cannot|could not|backend connection/i.test(notice);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-icon">
            <Radar size={20} />
          </div>
          <div>
            <b>
              HireHunt<span> AI</span>
            </b>
            <small>CAREER INTELLIGENCE</small>
          </div>
        </div>
        <div className="workspace-label">WORKSPACE</div>
        <nav>
          {nav.map(([name, Icon]) => (
            <button key={name} className={page === name ? 'nav-item active' : 'nav-item'} onClick={() => setPage(name)}>
              <Icon size={18} />
              {name}
              {name === 'Discover jobs' && jobs.length > 0 && <em>{jobs.length}</em>}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="connection">
            <span className="pulse" /> API connection <b>Local</b>
          </div>
          <button className="nav-item" onClick={() => setPage('My profile')}>
            <Settings size={18} /> Settings
          </button>
          <div className="user-chip">
            <div className="avatar">{(profile?.full_name || 'P').slice(0, 1).toUpperCase()}</div>
            <div>
              <b>{profile?.full_name || 'Your profile'}</b>
              <small>Candidate workspace</small>
            </div>
          </div>
        </div>
      </aside>
      <main className="main">
        <header className="topbar">
          <div className="crumb">
            Workspace <ChevronRight size={14} /> <b>{page}</b>
          </div>
          <div className="top-actions">
            <span className="local-pill">
              <span className="pulse" /> System ready
            </span>
            <button className="icon-btn" onClick={load} title="Refresh workspace">
              <RefreshCw size={16} />
            </button>
            <button
              className="icon-btn"
              onClick={() => setPage('Discovery runs')}
              title="Discovery runs & alerts"
            >
              <Bell size={16} />
              {hasRunAlerts && <span className="dot-badge" />}
            </button>
          </div>
        </header>
        <div className="content">
          {notice && (
            <div className={`notice ${isErrorNotice ? 'notice-error' : ''}`}>
              <CircleHelp size={16} />
              <span>{notice}</span>
              <button onClick={() => setNotice('')}>
                <X size={15} />
              </button>
            </div>
          )}

          {page === 'Overview' && (
            <div className="overview-grid">
              <div className="overview-main">
                <section className="hero-banner">
                  <div className="hero-copy">
                    <div className="hero-eyebrow">
                      <Radar size={13} /> YOUR CAREER RADAR
                    </div>
                    <h1>
                      {profile?.full_name ? (
                        <>
                          Good to see you, <em>{profile.full_name.split(' ')[0]}</em>.
                        </>
                      ) : (
                        <>
                          Career radar, <em>sharper</em> every run.
                        </>
                      )}
                    </h1>
                    <p>Company-first internship and early-career opportunity intelligence across direct boards and ATS portals.</p>
                  </div>
                  <div className="hero-actions">
                    <div className="hero-meta-row">
                      <span className="hero-pill">
                        <span className="pulse" /> {overviewStats.officialTotal} official &amp; ATS
                      </span>
                      <span className="hero-pill">{jobs.length} roles indexed</span>
                    </div>
                    <button className="cta-coral" disabled={busy} onClick={runDiscovery}>
                      <Sparkles size={16} /> Run discovery
                    </button>
                  </div>
                </section>

                <div className="bento-row">
                  <section className="bento-card">
                    <div className="bento-head">
                      <div>
                        <h2 className="bento-title">Pipeline statistics</h2>
                        <p className="bento-subtitle">
                          {statScope === 'official' ? 'Official & ATS coverage' : '70%+ match readiness'}
                        </p>
                      </div>
                      <div className="segmented">
                        <button
                          className={statScope === 'official' ? 'active' : ''}
                          onClick={() => setStatScope('official')}
                        >
                          Official
                        </button>
                        <button
                          className={statScope === 'matches' ? 'active' : ''}
                          onClick={() => setStatScope('matches')}
                        >
                          Matches
                        </button>
                      </div>
                    </div>
                    <div className="metric-pair">
                      <strong>{statNumerator}</strong>
                      <span>/ {jobs.length}</span>
                      <small>{jobs.length ? `${Math.round((statNumerator / statDenominator) * 100)}%` : '0%'}</small>
                    </div>
                    <div className="tick-strip" aria-hidden="true">
                      {Array.from({ length: 20 }, (_, i) => (
                        <span key={i} className={`tick ${i < filledTicks ? 'filled' : ''}`} />
                      ))}
                    </div>
                    <div className="inset-pair">
                      <div className="inset-tile">
                        <div className="inset-tile-icon">
                          <Target size={14} />
                        </div>
                        <strong>{overviewStats.strongMatches}</strong>
                        <span>Strong matches</span>
                      </div>
                      <div className="inset-tile">
                        <div className="inset-tile-icon">
                          <Building2 size={14} />
                        </div>
                        <strong>{companies.length}</strong>
                        <span>Companies tracked</span>
                      </div>
                    </div>
                  </section>

                  <section className="bento-card">
                    <div className="bento-head">
                      <div>
                        <h2 className="bento-title">Compensation &amp; trust</h2>
                        <p className="bento-subtitle">Stipend / CTC classification</p>
                      </div>
                    </div>
                    <div className="metric-pair">
                      <strong>{overviewStats.verifiedActive}</strong>
                      <span>verified</span>
                      <small>live checked</small>
                    </div>
                    <div className="stacked-bar" aria-hidden="true">
                      <span className="stacked-seg-paid" style={{ width: `${jobs.length ? paidPct : 34}%` }} />
                      <span className="stacked-seg-undisclosed" style={{ width: `${jobs.length ? undisclosedPct : 46}%` }} />
                      <span className="stacked-seg-other" style={{ width: `${jobs.length ? otherPct : 20}%` }} />
                    </div>
                    <div className="legend-list">
                      <div className="legend-item">
                        <span className="legend-label">
                          <span className="legend-dot" style={{ background: '#1a7d5b' }} />
                          Paid stipend / CTC
                        </span>
                        <b>{overviewStats.paid}</b>
                      </div>
                      <div className="legend-item">
                        <span className="legend-label">
                          <span className="legend-dot" style={{ background: '#a5eac5' }} />
                          Not disclosed
                        </span>
                        <b>{overviewStats.undisclosed}</b>
                      </div>
                      <div className="legend-item">
                        <span className="legend-label">
                          <span className="legend-dot" style={{ background: '#f49d6e' }} />
                          Unpaid / unclear
                        </span>
                        <b>{overviewStats.otherComp}</b>
                      </div>
                    </div>
                  </section>
                </div>

                <div>
                  <div className="section-head">
                    <div>
                      <h2>Recommended opportunities</h2>
                      <p>Ranked against your profile and preferences.</p>
                    </div>
                    <button className="text-button" onClick={() => setPage('Discover jobs')}>
                      View all <ArrowUpRight size={15} />
                    </button>
                  </div>
                  {jobs.filter((j) => isIndiaOpportunity(j) && j.hiring_status !== 'closed').length ? (
                    <div className="job-list">
                      {jobs
                        .filter((j) => isIndiaOpportunity(j) && j.hiring_status !== 'closed')
                        .slice()
                        .sort((a, b) => (b.match_score || 0) - (a.match_score || 0))
                        .slice(0, 4)
                        .map(jobCard)}
                    </div>
                  ) : (
                    <div className="empty">
                      <div className="empty-icon">
                        <FileSearch size={24} />
                      </div>
                      <h3>Your opportunity feed is ready</h3>
                      <p>Run discovery to search company career sites, ATS portals, and selected boards for relevant roles.</p>
                      <button className="primary" onClick={runDiscovery} disabled={busy}>
                        <Radar size={16} /> Start discovery
                      </button>
                    </div>
                  )}
                </div>
              </div>

              <aside className="overview-rail">
                <section className="rail-card source-mix-rail">
                  <div className="calendar-head">
                    <div>
                      <h2>Source mix</h2>
                      <p className="bento-subtitle">By discovery tier</p>
                    </div>
                    <span className="calendar-badge">{jobs.length} roles</span>
                  </div>
                  <div className="bar-columns compact-bars">
                    <div className="bar-col">
                      <span className="bar-val">{overviewStats.officialSite}</span>
                      <div className="bar-track">
                        <div
                          className="bar-fill official"
                          style={{
                            height: `${Math.max(16, Math.round((overviewStats.officialSite / overviewStats.maxSource) * 100))}%`,
                          }}
                        />
                      </div>
                      <span className="bar-lbl">Official</span>
                    </div>
                    <div className="bar-col">
                      <span className="bar-val">{overviewStats.atsBoard}</span>
                      <div className="bar-track">
                        <div
                          className="bar-fill ats"
                          style={{
                            height: `${Math.max(16, Math.round((overviewStats.atsBoard / overviewStats.maxSource) * 100))}%`,
                          }}
                        />
                      </div>
                      <span className="bar-lbl">ATS</span>
                    </div>
                    <div className="bar-col">
                      <span className="bar-val">{overviewStats.thirdParty}</span>
                      <div className="bar-track">
                        <div
                          className="bar-fill third"
                          style={{
                            height: `${Math.max(16, Math.round((overviewStats.thirdParty / overviewStats.maxSource) * 100))}%`,
                          }}
                        />
                      </div>
                      <span className="bar-lbl">3rd Party</span>
                    </div>
                  </div>
                  <div className="quick-actions-grid">
                    <button className="quick-action-btn" onClick={verify} disabled={busy}>
                      <CheckCircle2 size={13} /> Verify active
                    </button>
                    <button className="quick-action-btn" onClick={runMatch} disabled={busy}>
                      <Target size={13} /> Recalculate match
                    </button>
                  </div>
                </section>

                <section className="rail-card">
                  <div className="calendar-head">
                    <h2>Applications</h2>
                    <button className="text-button" onClick={() => setPage('Application tracker')}>
                      Tracker <ArrowUpRight size={13} />
                    </button>
                  </div>
                  <div className="pipeline-mini-grid">
                    <div className="pipeline-mini-cell">
                      <strong>{applications.length}</strong>
                      <span>Tracked</span>
                    </div>
                    <div className="pipeline-mini-cell">
                      <strong>{applications.filter((a) => a.status === 'interview' || a.status === 'assessment').length}</strong>
                      <span>Active</span>
                    </div>
                    <div className="pipeline-mini-cell">
                      <strong>{applications.filter((a) => a.status === 'selected').length}</strong>
                      <span>Selected</span>
                    </div>
                  </div>
                </section>

                <section className="rail-card">
                  <div className="calendar-head">
                    <h2>Discovery activity</h2>
                    <button className="text-button" onClick={() => setPage('Discovery runs')}>
                      All runs <ArrowUpRight size={13} />
                    </button>
                  </div>
                  <div className="tabs-underline">
                    <button className={runTab === 'all' ? 'active' : ''} onClick={() => setRunTab('all')}>
                      All ({runs.length})
                    </button>
                    <button className={runTab === 'completed' ? 'active' : ''} onClick={() => setRunTab('completed')}>
                      Completed
                    </button>
                    <button className={runTab === 'alerts' ? 'active' : ''} onClick={() => setRunTab('alerts')}>
                      Alerts
                    </button>
                  </div>
                  <div className="rail-list">
                    {visibleRailRuns.slice(0, 4).map((r) => (
                      <div className="rail-item" key={r.id}>
                        <div className="rail-item-icon">
                          <Activity size={14} />
                        </div>
                        <div className="rail-item-body">
                          <b>{String(r.agent_name || '').replace(/_/g, ' ')}</b>
                          <small>{r.created_at ? new Date(r.created_at).toLocaleString() : 'Recent execution'}</small>
                        </div>
                        <span className={`status ${r.status}`}>{String(r.status || '').replace(/_/g, ' ')}</span>
                      </div>
                    ))}
                    {!visibleRailRuns.length && <p className="muted">No discovery runs in this tab yet.</p>}
                  </div>
                </section>
              </aside>
            </div>
          )}

          {page === 'Discover jobs' && (
            <>
              <div className="page-heading">
                <div>
                  <div className="eyebrow">OPPORTUNITY INTELLIGENCE</div>
                  <h1>Discover jobs</h1>
                  <p>Prioritizes official company websites &amp; ATS portals with controlled 3rd-party coverage.</p>
                </div>
                <div className="heading-actions">
                  <button className="secondary" onClick={() => setExportOpen((o) => !o)}>
                    <Download size={15} /> Smart export (.txt)
                  </button>
                  <button className="primary" onClick={runDiscovery} disabled={busy}>
                    <Radar size={16} /> Discover vacancies
                  </button>
                </div>
              </div>
              {exportOpen && (
                <section className="export-panel">
                  <div className="export-head">
                    <div>
                      <h2>Smart job export (.txt)</h2>
                      <p>Downloads ranked open roles with direct job links tailored to your stipend &amp; location preferences.</p>
                    </div>
                    <button className="ghost" onClick={() => setExportOpen(false)}>
                      <X size={14} /> Close
                    </button>
                  </div>
                  <div className="filter-grid export-grid">
                    <label>
                      Preferred locations (comma-separated)
                      <input
                        value={exportLocations}
                        onChange={(e) => setExportLocations(e.target.value)}
                        placeholder="Pune, Bengaluru, Mumbai, Remote India"
                      />
                    </label>
                    <label>
                      Min good stipend (₹/mo)
                      <input
                        type="number"
                        min="0"
                        step="1000"
                        value={exportMinStipend}
                        onChange={(e) => setExportMinStipend(e.target.value)}
                        placeholder="e.g. 15000"
                      />
                    </label>
                    <label>
                      Min CTC (LPA, optional)
                      <input
                        type="number"
                        min="0"
                        step="0.5"
                        value={exportMinCtcLpa}
                        onChange={(e) => setExportMinCtcLpa(e.target.value)}
                        placeholder="e.g. 6"
                      />
                    </label>
                    <label>
                      Max listings in file
                      <input
                        type="number"
                        min="1"
                        max="200"
                        value={exportLimit}
                        onChange={(e) => setExportLimit(e.target.value)}
                      />
                    </label>
                  </div>
                  <div className="filter-footer">
                    <div className="check-group">
                      <label className="check-filter">
                        <input type="checkbox" checked={exportStrictLoc} onChange={(e) => setExportStrictLoc(e.target.checked)} /> Strict location match
                      </label>
                      <label className="check-filter">
                        <input type="checkbox" checked={exportIncludeRemote} onChange={(e) => setExportIncludeRemote(e.target.checked)} /> Include Remote India
                      </label>
                      <label className="check-filter">
                        <input type="checkbox" checked={exportOfficialOnly} onChange={(e) => setExportOfficialOnly(e.target.checked)} /> Official &amp; ATS only
                      </label>
                      <label className="check-filter">
                        <input type="checkbox" checked={exportIncludeUndisclosed} onChange={(e) => setExportIncludeUndisclosed(e.target.checked)} /> Include undisclosed pay
                      </label>
                    </div>
                    <div className="filter-actions">
                      <button className="primary" onClick={downloadSmartExport} disabled={busy}>
                        <Download size={15} /> Download .txt
                      </button>
                    </div>
                  </div>
                </section>
              )}
              <div className="preset-bar">
                <div className="segmented">
                  {[
                    ['all', 'All roles'],
                    ['internship', 'Internships'],
                    ['graduate', 'Graduate'],
                    ['full_time', 'Full-time'],
                  ].map(([val, label]) => (
                    <button key={val} className={filter === val ? 'active' : ''} onClick={() => setFilter(val)}>
                      {label}
                    </button>
                  ))}
                </div>
                <div className="segmented">
                  <button
                    className={sourceTierFilter === '' ? 'active' : ''}
                    onClick={() => setSourceTierFilter('')}
                  >
                    All sources
                  </button>
                  <button
                    className={sourceTierFilter === 'official_only' ? 'active' : ''}
                    onClick={() => setSourceTierFilter('official_only')}
                  >
                    Official &amp; ATS only
                  </button>
                </div>
              </div>
              <div className="filter-panel">
                <div className="filter-grid">
                  <label className="filter-search">
                    Search
                    <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Role, company or keyword" />
                  </label>
                  <label>
                    Source
                    <select value={sourceTierFilter} onChange={(e) => setSourceTierFilter(e.target.value)}>
                      <option value="">All sources</option>
                      <option value="official_only">Official &amp; ATS only</option>
                      <option value="official_company">Official Website</option>
                      <option value="company_ats">Company ATS</option>
                      <option value="third_party">3rd Party</option>
                    </select>
                  </label>
                  <label>
                    Employment
                    <select value={filter} onChange={(e) => setFilter(e.target.value)}>
                      <option value="all">Any type</option>
                      <option value="internship">Internship</option>
                      <option value="graduate">Graduate / fresher</option>
                      <option value="full_time">Full-time</option>
                      <option value="contract">Contract</option>
                    </select>
                  </label>
                  <label>
                    Domain
                    <input value={domainFilter} onChange={(e) => setDomainFilter(e.target.value)} placeholder="Backend, AI/ML..." />
                  </label>
                  <label>
                    Location
                    <input value={locationFilter} onChange={(e) => setLocationFilter(e.target.value)} placeholder="Pune, Bengaluru, Remote" />
                  </label>
                  <label>
                    Country
                    <input value={countryFilter} onChange={(e) => setCountryFilter(e.target.value)} placeholder="India / IN / IND" />
                  </label>
                  <label>
                    Work mode
                    <select value={workModeFilter} onChange={(e) => setWorkModeFilter(e.target.value)}>
                      <option value="">Any mode</option>
                      <option value="remote">Remote</option>
                      <option value="hybrid">Hybrid</option>
                      <option value="onsite">On-site</option>
                    </select>
                  </label>
                  <label>
                    PPO
                    <select value={ppoFilter} onChange={(e) => setPpoFilter(e.target.value)}>
                      <option value="">Any PPO status</option>
                      <option value="confirmed">Confirmed</option>
                      <option value="indicated">Indicated</option>
                      <option value="unknown">Unknown</option>
                    </select>
                  </label>
                  <label>
                    Vacancy status
                    <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                      <option value="">Any status</option>
                      <option value="active">Active</option>
                      <option value="uncertain">Uncertain</option>
                      <option value="closed">Closed</option>
                    </select>
                  </label>
                  <label>
                    Compensation
                    <select value={stipendStatusFilter} onChange={(e) => setStipendStatusFilter(e.target.value)}>
                      <option value="">Any compensation</option>
                      <option value="paid">Paid (Stipend / CTC)</option>
                      <option value="unpaid">Unpaid</option>
                      <option value="undisclosed">Not disclosed</option>
                      <option value="unclear">Unclear</option>
                    </select>
                  </label>
                  <label>
                    Min stipend (₹/mo)
                    <input type="number" min="0" value={minStipend} onChange={(e) => setMinStipend(e.target.value)} placeholder="e.g. 15000" />
                  </label>
                  <label>
                    Min CTC (LPA)
                    <input type="number" min="0" step="0.5" value={minCtcLpa} onChange={(e) => setMinCtcLpa(e.target.value)} placeholder="e.g. 6" />
                  </label>
                  <label>
                    Minimum match %
                    <input type="number" min="0" max="100" value={minScore} onChange={(e) => setMinScore(e.target.value)} placeholder="e.g. 65" />
                  </label>
                  <label className="filter-span-2">
                    Sort by
                    <select value={sortBy} onChange={(e) => setSortBy(e.target.value)}>
                      <option value="match">Best match</option>
                      <option value="relevance">Engine relevance</option>
                      <option value="recent">Recently found</option>
                      <option value="stipend">Highest stipend</option>
                      <option value="ctc">Highest CTC</option>
                    </select>
                  </label>
                </div>
                <div className="filter-footer">
                  <div className="check-group">
                    <label className="check-filter">
                      <input type="checkbox" checked={verifiedOnly} onChange={(e) => setVerifiedOnly(e.target.checked)} /> Verified active only
                    </label>
                    <label className="check-filter">
                      <input type="checkbox" checked={includeThirdParty} onChange={(e) => setIncludeThirdParty(e.target.checked)} /> Include 3rd-party fallback (~25%)
                    </label>
                  </div>
                  <div className="filter-actions">
                    <button className="secondary" onClick={clearJobFilters}>
                      Clear filters
                    </button>
                    <button className="secondary" onClick={cleanupOldJobs} disabled={busy}>
                      <Trash2 size={15} /> Clean old jobs
                    </button>
                    <button className="secondary" onClick={reExtract} disabled={busy}>
                      <Sparkles size={15} /> Re-extract fields
                    </button>
                    <button className="secondary" onClick={verify} disabled={busy}>
                      <CheckCircle2 size={15} /> Verify listings
                    </button>
                    <button className="secondary" onClick={runMatch} disabled={busy}>
                      <Target size={15} /> Recalculate matches
                    </button>
                  </div>
                </div>
              </div>
              <div className="results-label">
                {visibleJobs.length} matching opportunities <span>· filters apply immediately</span>
              </div>
              {visibleJobs.length ? (
                <div className="job-list">{visibleJobs.map(jobCard)}</div>
              ) : (
                <div className="empty compact">
                  <div className="empty-icon">
                    <FileSearch size={22} />
                  </div>
                  <h3>No opportunities match current filters</h3>
                  <p>Run discovery or broaden your filters.</p>
                </div>
              )}
            </>
          )}

          {page === 'Application tracker' && (
            <>
              <div className="page-heading">
                <div>
                  <div className="eyebrow">APPLICATION PIPELINE</div>
                  <h1>Application tracker</h1>
                  <p>Keep a manual record of every application and open the employer&apos;s portal to check decisions.</p>
                </div>
              </div>
              <div className="application-add">
                <input value={manualCompany} onChange={(e) => setManualCompany(e.target.value)} placeholder="Company name" />
                <input value={manualRole} onChange={(e) => setManualRole(e.target.value)} placeholder="Job title / internship role" />
                <input value={manualApplyUrl} onChange={(e) => setManualApplyUrl(e.target.value)} placeholder="Job application link (optional)" />
                <input value={manualStatusUrl} onChange={(e) => setManualStatusUrl(e.target.value)} placeholder="Candidate portal / status-check link (optional)" />
                <button className="primary" onClick={addManualApplication} disabled={!manualCompany.trim() || !manualRole.trim() || busy}>
                  <Plus size={15} /> Add application
                </button>
              </div>
              <div className="folder-summary">
                <span>{applications.length} applications tracked</span>
                <span>{applications.filter((a) => a.status === 'interview' || a.status === 'assessment').length} in progress</span>
                <span>{applications.filter((a) => a.status === 'selected').length} selected</span>
                <span>{applications.filter((a) => a.status === 'rejected').length} rejected</span>
              </div>
              <div className="application-list">
                {applications.map((a) => (
                  <article className="application-card" key={a.id}>
                    <div className="application-heading">
                      <div>
                        <h3>{a.company_name}</h3>
                        <p>{a.job_title}</p>
                      </div>
                      <span className={`status ${a.status}`}>{a.status}</span>
                    </div>
                    <div className="application-fields">
                      <label>
                        Status
                        <select value={a.status} onChange={(e) => editApplication(a.id, { status: e.target.value })}>
                          <option value="saved">Saved</option>
                          <option value="applied">Applied</option>
                          <option value="assessment">Assessment</option>
                          <option value="interview">Interview</option>
                          <option value="selected">Selected / Approved</option>
                          <option value="rejected">Rejected</option>
                          <option value="withdrawn">Withdrawn</option>
                        </select>
                      </label>
                      <label>
                        Applied on
                        <input
                          type="date"
                          value={a.applied_at ? a.applied_at.slice(0, 10) : ''}
                          onChange={(e) =>
                            editApplication(a.id, {
                              applied_at: e.target.value ? new Date(`${e.target.value}T12:00:00`).toISOString() : null,
                            })
                          }
                        />
                      </label>
                      <label className="application-url">
                        Status-check portal URL
                        <input
                          value={a.status_check_url || ''}
                          onChange={(e) => editApplication(a.id, { status_check_url: e.target.value })}
                          placeholder="Paste candidate portal / application status link"
                        />
                      </label>
                      <label className="application-url">
                        Notes
                        <input
                          value={a.notes || ''}
                          onChange={(e) => editApplication(a.id, { notes: e.target.value })}
                          placeholder="Recruiter contact, assessment date, follow-up..."
                        />
                      </label>
                    </div>
                    <div className="application-actions">
                      {safeHref(a.application_url) && (
                        <a className="link-btn" href={safeHref(a.application_url)} target="_blank" rel="noopener noreferrer">
                          Original job listing <ArrowUpRight size={14} />
                        </a>
                      )}
                      {safeHref(a.status_check_url) && (
                        <a className="link-btn" href={safeHref(a.status_check_url)} target="_blank" rel="noopener noreferrer">
                          Check application status <ArrowUpRight size={14} />
                        </a>
                      )}
                      <button className="primary" onClick={() => saveApplication(a)} disabled={busy}>
                        Save changes
                      </button>
                    </div>
                  </article>
                ))}
                {!applications.length && (
                  <div className="empty">
                    <div className="empty-icon">
                      <ClipboardList size={22} />
                    </div>
                    <h3>No applications tracked yet</h3>
                    <p>Go to Discover jobs and click “I applied · Track” after applying manually.</p>
                    <button className="primary" onClick={() => setPage('Discover jobs')}>
                      Browse opportunities
                    </button>
                  </div>
                )}
              </div>
            </>
          )}

          {page === 'Companies' && (
            <>
              <div className="page-heading">
                <div>
                  <div className="eyebrow">COMPANY INTELLIGENCE</div>
                  <h1>Company workspace</h1>
                  <p>Shortlist employers, organize them into folders and manually track your application outcome.</p>
                </div>
              </div>
              <div className="add-company">
                <input value={companyName} onChange={(e) => setCompanyName(e.target.value)} placeholder="Company name to shortlist" />
                <input value={companyCareers} onChange={(e) => setCompanyCareers(e.target.value)} placeholder="Careers / ATS board URL (optional)" />
                <button className="primary" onClick={addCompany}>
                  <Plus size={16} /> Add company
                </button>
              </div>
              <div className="folder-toolbar">
                <div className="folder-create">
                  <input value={folderName} onChange={(e) => setFolderName(e.target.value)} placeholder="New folder e.g. Dream companies" />
                  <button className="secondary" onClick={createFolder}>
                    <Plus size={15} /> Create folder
                  </button>
                </div>
                <div className="folder-filters">
                  <select value={companyFolderFilter} onChange={(e) => setCompanyFolderFilter(e.target.value)}>
                    <option value="all">All folders</option>
                    <option value="none">Unassigned</option>
                    {folders.map((f) => (
                      <option key={f.id} value={f.id}>
                        {f.name}
                      </option>
                    ))}
                  </select>
                  <select value={companyStatusFilter} onChange={(e) => setCompanyStatusFilter(e.target.value)}>
                    <option value="all">All statuses</option>
                    <option value="discovered">Discovered</option>
                    <option value="shortlisted">Shortlisted</option>
                    <option value="applied">Applied</option>
                    <option value="accepted">Accepted</option>
                    <option value="rejected">Rejected</option>
                  </select>
                </div>
              </div>
              <div className="folder-summary">
                <span>{visibleCompanies.length} companies shown</span>
                <span>{folders.length} custom folders</span>
                <span>Statuses are changed manually</span>
              </div>
              <div className="company-grid">
                {visibleCompanies.map((c) => (
                  <div className="company-card company-work-card" key={c.id}>
                    <div className="company-avatar">{c.name.slice(0, 1).toUpperCase()}</div>
                    <div className="company-info">
                      <b>{c.name}</b>
                      <small>
                        {c.industry || 'Industry not classified'} · {c.headquarters || 'Location unknown'}
                      </small>
                      <small>{c.folder_name || 'No folder assigned'}</small>
                    </div>
                    <div className="company-controls">
                      <label>
                        Folder
                        <select
                          value={c.folder_id ?? ''}
                          onChange={(e) => updateCompany(c, { folder_id: e.target.value ? Number(e.target.value) : null })}
                        >
                          <option value="">Unassigned</option>
                          {folders.map((f) => (
                            <option key={f.id} value={f.id}>
                              {f.name}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Status
                        <select
                          className={`pipeline-${c.pipeline_status}`}
                          value={c.pipeline_status}
                          onChange={(e) => updateCompany(c, { pipeline_status: e.target.value as Company['pipeline_status'] })}
                        >
                          <option value="discovered">Discovered</option>
                          <option value="shortlisted">Shortlisted</option>
                          <option value="applied">Applied</option>
                          <option value="accepted">Accepted</option>
                          <option value="rejected">Rejected</option>
                        </select>
                      </label>
                    </div>
                    <div className="company-card-actions">
                      <button
                        className="ghost"
                        onClick={() => act('Company extraction', () => api(`/companies/${c.id}/extract`, { method: 'POST' }))}
                      >
                        Fetch jobs
                      </button>
                      {safeHref(c.careers_url) && (
                        <a className="link-btn" href={safeHref(c.careers_url)} target="_blank" rel="noopener noreferrer">
                          Careers page <ArrowUpRight size={13} />
                        </a>
                      )}
                    </div>
                  </div>
                ))}
                {!visibleCompanies.length && (
                  <div className="empty">
                    <div className="empty-icon">
                      <Building2 size={22} />
                    </div>
                    <h3>No companies in this view</h3>
                    <p>Add a company or change the folder/status filters.</p>
                  </div>
                )}
              </div>
            </>
          )}

          {page === 'Discovery runs' && (
            <>
              <div className="page-heading">
                <div>
                  <div className="eyebrow">AUTONOMOUS SYSTEM</div>
                  <h1>Discovery monitor</h1>
                  <p>Review the activity and source distribution of your discovery pipeline.</p>
                </div>
                <button className="primary" onClick={runDiscovery} disabled={busy}>
                  <RefreshCw size={16} /> Run now
                </button>
              </div>
              <div className="panel">
                <div className="panel-title">
                  <h2>Agent execution history</h2>
                  <span>{runs.length} runs</span>
                </div>
                {runs.map((r) => (
                  <div className="run-row detailed" key={r.id}>
                    <span className={`run-dot ${r.status}`} />
                    <div>
                      <b>{r.agent_name.replaceAll('_', ' ')}</b>
                      <small>{r.created_at ? new Date(r.created_at).toLocaleString() : 'Run'}</small>
                      {r.metadata_json && (r.metadata_json.official_jobs != null || r.metadata_json.ats_jobs != null) && (
                        <small>
                          Official: {r.metadata_json.official_jobs ?? 0} · ATS: {r.metadata_json.ats_jobs ?? 0} · 3rd-party:{' '}
                          {r.metadata_json.aggregator_jobs ?? 0}
                          {r.metadata_json.ats_boards_checked != null ? ` · ATS boards checked: ${r.metadata_json.ats_boards_checked}` : ''}
                        </small>
                      )}
                      {r.error_message && <small className="error-text">{r.error_message}</small>}
                    </div>
                    <span className={`status ${r.status}`}>{r.status}</span>
                    <span className="run-count">{r.items_found} found</span>
                  </div>
                ))}
                {!runs.length && (
                  <div className="empty compact">
                    <div className="empty-icon">
                      <Activity size={22} />
                    </div>
                    <p>Agent runs will appear here.</p>
                  </div>
                )}
              </div>
              <div className="hint">
                <Sparkles size={17} />
                <div>
                  <b>Discovery needs a search provider</b>
                  <p>
                    Set TAVILY_API_KEY in the project root .env file to activate live web discovery. Without it, the run
                    reports needs_configuration instead of fabricating results.
                  </p>
                </div>
              </div>
            </>
          )}

          {page === 'My profile' && (
            <>
              <div className="page-heading">
                <div>
                  <div className="eyebrow">MATCHING CONFIGURATION</div>
                  <h1>My profile</h1>
                  <p>Your details determine which opportunities HireHunt prioritizes.</p>
                </div>
                <button className="primary" onClick={saveProfile} disabled={!profile}>
                  <CheckCircle2 size={16} /> Save profile
                </button>
              </div>
              {profile ? (
                <>
                  <div className="panel profile-panel">
                    <div className="panel-title">
                      <h2>Candidate details</h2>
                      <span>Used for eligibility and matching</span>
                    </div>
                    {renderProfileFields(profile, (next) => setProfile({ ...profile, ...next }))}
                  </div>
                  <div className="panel">
                    <div className="panel-title">
                      <div>
                        <h2>Skills</h2>
                        <p>Skills contribute to your match score.</p>
                      </div>
                    </div>
                    <div className="skill-add">
                      <input
                        value={skill}
                        onChange={(e) => setSkill(e.target.value)}
                        onKeyDown={(e) => e.key === 'Enter' && addSkill()}
                        placeholder="Add a skill e.g. Python, Java, SQL"
                      />
                      <button className="secondary" onClick={addSkill}>
                        <Plus size={15} /> Add skill
                      </button>
                    </div>
                    <div className="skills">
                      {skills.map((s) => (
                        <span className="skill-tag" key={s.id}>
                          {s.name}
                          <button onClick={() => act('Skill removed', () => api(`/profile/skills/${s.id}`, { method: 'DELETE' }))}>
                            <X size={12} />
                          </button>
                        </span>
                      ))}
                      {!skills.length && <small className="muted">Add your technical skills to improve matching.</small>}
                    </div>
                  </div>
                  <div className="panel">
                    <div className="panel-title">
                      <div>
                        <h2>Resume</h2>
                        <p>Upload PDF, DOCX or TXT to store searchable resume text for skill &amp; fit matching.</p>
                      </div>
                    </div>
                    <div className="resume-upload">
                      <span>
                        <Upload size={14} style={{ verticalAlign: 'text-bottom', marginRight: 6 }} />
                        Choose a PDF, DOCX, or TXT file (up to 8 MB)
                      </span>
                      <input
                        type="file"
                        accept=".pdf,.docx,.txt"
                        onChange={async (e) => {
                          const f = e.target.files?.[0];
                          if (!f) return;
                          const fd = new FormData();
                          fd.append('file', f);
                          await act('Resume upload', () => api('/profile/resume', { method: 'POST', body: fd }));
                        }}
                      />
                    </div>
                  </div>
                </>
              ) : (
                <div className="panel profile-panel">
                  <div className="panel-title">
                    <div>
                      <h2>Set up your candidate profile</h2>
                      <p>HireHunt uses this information to discover and rank relevant roles.</p>
                    </div>
                  </div>
                  {renderProfileFields(profileDraft, setProfileDraft)}
                  <div style={{ marginTop: 18 }}>
                    <button className="primary" onClick={createProfile} disabled={!profileDraft.full_name.trim()}>
                      <CheckCircle2 size={16} /> Create profile
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </main>
    </div>
  );
}
