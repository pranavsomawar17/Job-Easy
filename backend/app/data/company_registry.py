"""Curated employers, official career domains, verified public ATS endpoints, and domain classification.

Domains and ATS feeds are search/harvest targets. Every discovered posting must still
be verified for relevance, India eligibility, and authentic company attribution.
"""

TARGET_COMPANIES = [
    # Indian IT, Engineering & Consulting Leaders
    {
        "name": "Tata Consultancy Services",
        "aliases": ["TCS", "TCS iBegin", "Tata Consultancy"],
        "domain": "tcs.com",
        "extra_domains": ["ibegin.tcs.com"],
        "careers_url": "https://www.tcs.com/careers",
    },
    {
        "name": "Tata Technologies",
        "domain": "tatatechnologies.com",
        "careers_url": "https://www.tatatechnologies.com/careers/",
    },
    {
        "name": "Tata Elxsi",
        "domain": "tataelxsi.com",
        "careers_url": "https://www.tataelxsi.com/careers",
    },
    {
        "name": "Tata Motors",
        "domain": "tatamotors.com",
        "careers_url": "https://www.tatamotors.com/careers/",
    },
    {
        "name": "Accenture",
        "aliases": ["Accenture India"],
        "domain": "accenture.com",
        "careers_url": "https://www.accenture.com/in-en/careers",
    },
    {
        "name": "Infosys",
        "domain": "infosys.com",
        "extra_domains": ["career.infosys.com"],
        "careers_url": "https://career.infosys.com/",
    },
    {
        "name": "Wipro",
        "domain": "wipro.com",
        "extra_domains": ["careers.wipro.com"],
        "careers_url": "https://careers.wipro.com/",
    },
    {
        "name": "Capgemini",
        "domain": "capgemini.com",
        "careers_url": "https://www.capgemini.com/in-en/careers/",
    },
    {
        "name": "Cognizant",
        "domain": "cognizant.com",
        "extra_domains": ["careers.cognizant.com"],
        "careers_url": "https://careers.cognizant.com/india-en/",
    },
    {
        "name": "HCLTech",
        "aliases": ["HCL", "HCL Technologies"],
        "domain": "hcltech.com",
        "careers_url": "https://www.hcltech.com/careers",
    },
    {
        "name": "Tech Mahindra",
        "domain": "techmahindra.com",
        "careers_url": "https://www.techmahindra.com/careers/",
    },
    {
        "name": "LTIMindtree",
        "aliases": ["LTI Mindtree"],
        "domain": "ltimindtree.com",
        "careers_url": "https://www.ltimindtree.com/careers/",
    },
    {
        "name": "Persistent Systems",
        "aliases": ["Persistent"],
        "domain": "persistent.com",
        "careers_url": "https://www.persistent.com/careers/",
    },

    # Global Tech & Semiconductor Hubs in India (with direct Workday / ATS / career portals)
    {
        "name": "Amazon",
        "aliases": ["Amazon India", "Amazon Web Services"],
        "domain": "amazon.jobs",
        "careers_url": "https://www.amazon.jobs/en/locations/india",
    },
    {
        "name": "Microsoft",
        "aliases": ["Microsoft India"],
        "domain": "careers.microsoft.com",
        "extra_domains": ["microsoft.com"],
        "careers_url": "https://careers.microsoft.com/",
    },
    {
        "name": "Google",
        "aliases": ["Google India"],
        "domain": "careers.google.com",
        "extra_domains": ["google.com/about/careers"],
        "careers_url": "https://www.google.com/about/careers/applications/",
    },
    {
        "name": "IBM",
        "aliases": ["IBM India"],
        "domain": "ibm.com",
        "careers_url": "https://www.ibm.com/in-en/careers",
    },
    {
        "name": "NVIDIA",
        "aliases": ["Nvidia India"],
        "domain": "nvidia.com",
        "careers_url": "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite",
        "ats": {"provider": "workday", "host": "nvidia.wd5.myworkdayjobs.com", "tenant": "nvidia", "board": "NVIDIAExternalCareerSite"},
    },
    {
        "name": "Adobe",
        "aliases": ["Adobe India"],
        "domain": "adobe.com",
        "careers_url": "https://adobe.wd5.myworkdayjobs.com/external_experienced",
        "ats": {"provider": "workday", "host": "adobe.wd5.myworkdayjobs.com", "tenant": "adobe", "board": "external_university"},
    },
    {
        "name": "Qualcomm",
        "aliases": ["Qualcomm India"],
        "domain": "qualcomm.com",
        "careers_url": "https://qualcomm.wd5.myworkdayjobs.com/External",
        "ats": {"provider": "workday", "host": "qualcomm.wd5.myworkdayjobs.com", "tenant": "qualcomm", "board": "External"},
    },
    {
        "name": "Salesforce",
        "aliases": ["Salesforce India"],
        "domain": "salesforce.com",
        "careers_url": "https://salesforce.wd12.myworkdayjobs.com/External_Career_Site",
        "ats": {"provider": "workday", "host": "salesforce.wd12.myworkdayjobs.com", "tenant": "salesforce", "board": "External_Career_Site"},
    },
    {
        "name": "Cisco",
        "aliases": ["Cisco India"],
        "domain": "cisco.com",
        "extra_domains": ["jobs.cisco.com"],
        "careers_url": "https://jobs.cisco.com/",
    },
    {
        "name": "Intel",
        "aliases": ["Intel India"],
        "domain": "intel.com",
        "careers_url": "https://intel.wd1.myworkdayjobs.com/External",
        "ats": {"provider": "workday", "host": "intel.wd1.myworkdayjobs.com", "tenant": "intel", "board": "External"},
    },
    {
        "name": "Atlassian",
        "aliases": ["Atlassian India"],
        "domain": "atlassian.com",
        "careers_url": "https://www.atlassian.com/company/careers",
    },
    {
        "name": "Intuit",
        "aliases": ["Intuit India"],
        "domain": "intuit.com",
        "extra_domains": ["jobs.intuit.com"],
        "careers_url": "https://jobs.intuit.com/",
    },
    {
        "name": "Bosch",
        "aliases": ["Bosch India", "Bosch Global Software Technologies", "BGSW"],
        "domain": "bosch.in",
        "extra_domains": ["bosch.com"],
        "careers_url": "https://jobs.smartrecruiters.com/BoschGroup",
        "ats": {"provider": "smartrecruiters", "board": "BoschGroup"},
    },
    {
        "name": "ServiceNow",
        "domain": "servicenow.com",
        "extra_domains": ["careers.servicenow.com"],
        "careers_url": "https://careers.servicenow.com/",
    },
    {
        "name": "Oracle",
        "aliases": ["Oracle India"],
        "domain": "oracle.com",
        "careers_url": "https://www.oracle.com/in/corporate/careers/",
    },
    {
        "name": "SAP",
        "aliases": ["SAP Labs", "SAP India"],
        "domain": "sap.com",
        "extra_domains": ["jobs.sap.com"],
        "careers_url": "https://jobs.sap.com/",
    },
    {
        "name": "JPMorgan Chase",
        "aliases": ["J.P. Morgan", "JPMorgan"],
        "domain": "jpmorganchase.com",
        "careers_url": "https://careers.jpmorgan.com/",
    },
    {
        "name": "Goldman Sachs",
        "domain": "goldmansachs.com",
        "careers_url": "https://www.goldmansachs.com/careers/",
    },

    # Big 4 Consulting
    {"name": "Deloitte", "domain": "deloitte.com", "careers_url": "https://www2.deloitte.com/in/en/careers/students.html"},
    {"name": "EY", "domain": "ey.com", "careers_url": "https://www.ey.com/en_in/careers"},
    {"name": "PwC", "domain": "pwc.com", "extra_domains": ["pwc.in"], "careers_url": "https://www.pwc.in/careers.html"},
    {"name": "KPMG", "domain": "kpmg.com", "careers_url": "https://kpmg.com/in/en/home/careers.html"},

    # Indian Product, SaaS, Fintech & Tech Companies (many with open ATS APIs!)
    {
        "name": "Zoho",
        "aliases": ["Zoho Corp"],
        "domain": "zohocorp.com",
        "extra_domains": ["zoho.com"],
        "careers_url": "https://www.zoho.com/careers/",
    },
    {
        "name": "Freshworks",
        "domain": "freshworks.com",
        "careers_url": "https://jobs.smartrecruiters.com/Freshworks",
        "ats": {"provider": "smartrecruiters", "board": "Freshworks"},
    },
    {
        "name": "Razorpay",
        "aliases": ["Razorpay Software"],
        "domain": "razorpay.com",
        "careers_url": "https://job-boards.greenhouse.io/razorpaysoftwareprivatelimited",
        "ats": {"provider": "greenhouse", "board": "razorpaysoftwareprivatelimited"},
    },
    {
        "name": "Groww",
        "domain": "groww.in",
        "careers_url": "https://boards.greenhouse.io/groww",
        "ats": {"provider": "greenhouse", "board": "groww"},
    },
    {
        "name": "PhonePe",
        "domain": "phonepe.com",
        "careers_url": "https://www.phonepe.com/careers/",
        "ats": {"provider": "greenhouse", "board": "phonepe"},
    },
    {
        "name": "Meesho",
        "domain": "meesho.io",
        "extra_domains": ["meesho.com"],
        "careers_url": "https://jobs.lever.co/meesho",
        "ats": {"provider": "lever", "board": "meesho"},
    },
    {
        "name": "Flipkart",
        "domain": "flipkartcareers.com",
        "extra_domains": ["flipkart.com"],
        "careers_url": "https://www.flipkartcareers.com/",
    },
    {
        "name": "Swiggy",
        "domain": "swiggy.com",
        "extra_domains": ["careers.swiggy.in", "careers.swiggy.com"],
        "careers_url": "https://careers.swiggy.com/",
    },
    {
        "name": "CRED",
        "domain": "cred.club",
        "extra_domains": ["careers.cred.club"],
        "careers_url": "https://careers.cred.club/",
    },
    {
        "name": "Postman",
        "domain": "postman.com",
        "careers_url": "https://job-boards.greenhouse.io/postman",
        "ats": {"provider": "greenhouse", "board": "postman"},
    },
    {
        "name": "BrowserStack",
        "domain": "browserstack.com",
        "careers_url": "https://www.browserstack.com/careers",
        "ats": {"provider": "greenhouse", "board": "browserstack"},
    },
    {
        "name": "Chargebee",
        "domain": "chargebee.com",
        "careers_url": "https://www.chargebee.com/company/careers/",
        "ats": {"provider": "greenhouse", "board": "chargebee"},
    },
    {
        "name": "Zerodha",
        "domain": "zerodha.com",
        "extra_domains": ["zerodha.tech"],
        "careers_url": "https://zerodha.com/careers/",
    },
    {
        "name": "Zomato",
        "aliases": ["Eternal"],
        "domain": "zomato.com",
        "careers_url": "https://www.zomato.com/careers",
    },
    {
        "name": "Paytm",
        "domain": "paytm.com",
        "careers_url": "https://paytm.com/careers/",
    },
    {
        "name": "Rubrik",
        "domain": "rubrik.com",
        "careers_url": "https://www.rubrik.com/company/careers",
        "ats": {"provider": "greenhouse", "board": "rubrik"},
    },
    {
        "name": "Databricks",
        "domain": "databricks.com",
        "careers_url": "https://www.databricks.com/company/careers",
        "ats": {"provider": "greenhouse", "board": "databricks"},
    },
    {
        "name": "Cloudflare",
        "domain": "cloudflare.com",
        "careers_url": "https://www.cloudflare.com/careers/",
        "ats": {"provider": "greenhouse", "board": "cloudflare"},
    },
    {
        "name": "Stripe",
        "domain": "stripe.com",
        "careers_url": "https://stripe.com/jobs",
        "ats": {"provider": "greenhouse", "board": "stripe"},
    },
    {
        "name": "Confluent",
        "domain": "confluent.io",
        "careers_url": "https://jobs.ashbyhq.com/confluent",
        "ats": {"provider": "ashby", "board": "confluent"},
    },
    {
        "name": "Commure",
        "domain": "commure.com",
        "careers_url": "https://jobs.ashbyhq.com/commure",
        "ats": {"provider": "ashby", "board": "commure"},
    },
]

# Third-party job boards & aggregators (bounded fallback only; never dominate discovery).
AGGREGATOR_DOMAINS = {
    "linkedin.com", "internshala.com", "indeed.com", "indeed.co.in",
    "naukri.com", "glassdoor.com", "glassdoor.co.in", "foundit.in",
    "wellfound.com", "shine.com", "unstop.com", "instahyre.com",
    "cutshort.io", "hirist.tech", "hirist.com", "cuvette.tech",
    "ambitionbox.com", "simplyhired.com", "simplyhired.co.in",
    "jooble.org", "freshersworld.com", "timesjobs.com", "monsterindia.com",
    "apna.co", "workindia.in", "prosple.com", "ziprecruiter.com",
    "talent.com", "weekday.works", "turing.com", "arc.dev",
    "remotive.com", "remoteok.com", "weworkremotely.com", "builtin.com",
    "levels.fyi", "ycombinator.com", "himalayas.app", "placementindia.com",
    "freshersnow.com", "offcampusjobs4u.com", "talentd.in", "jobhai.com",
    "jobzonecareer.online", "devsunite.com", "careersat.tech", "cloudsoftsol.com",
    "remoterocketship.com", "myinternships.in", "jobgether.com", "gethiredfaster.in",
    "fresheropenings.com", "talentbattle.in", "jobaaj.com", "internguru.com",
    "internset.com", "hiredoor.in", "campusreality.in", "desiqna.in",
    "snaphunt.com", "expertia.ai", "adzuna.in", "adzuna.com",
    "careerjet.co.in", "dailyremote.com", "workingnomads.com", "flexjobs.com",
    "jobinsider.in", "turahire.com", "freshersvoice.com", "offcampusjobs.in",
    "prepinsta.com", "placementseason.com", "talentify.in", "gofresher.in",
    "justnk.in", "placement-officer.com", "fresherworld.com", "fresherslive.com",
}

# Non-job informational/article/Q&A domains that must never be saved as vacancies.
NOISE_DOMAINS = {
    "quora.com", "reddit.com", "geeksforgeeks.org", "medium.com",
    "youtube.com", "wikipedia.org", "stackoverflow.com", "chegg.com",
    "coursehero.com", "scribd.com", "slideshare.net", "facebook.com",
    "instagram.com", "x.com", "twitter.com", "pinterest.com",
    "interviewbit.com", "leetcode.com", "prepinsta.com", "javatpoint.com",
    "tutorialspoint.com", "w3schools.com", "upgrad.com", "coursera.org",
    "udemy.com", "simplilearn.com", "shiksha.com", "collegedunia.com",
    "careers360.com", "groups.google.com", "sites.google.com", "docs.google.com",
    "blogspot.com", "wordpress.com", "netlify.app", "vercel.app", "github.io",
    "indiatimes.com", "timesofindia.com", "economictimes.com", "hindustantimes.com",
    "livemint.com", "business-standard.com", "moneycontrol.com", "ndtv.com",
    "yourstory.com", "inc42.com", "techcrunch.com",
}

# Company-operated public ATS hosts. These are official employer application portals,
# NOT third-party aggregators.
PUBLIC_ATS_DOMAINS = [
    "boards.greenhouse.io",
    "job-boards.greenhouse.io",
    "jobs.lever.co",
    "jobs.ashbyhq.com",
    "jobs.smartrecruiters.com",
    "apply.workable.com",
    "recruitee.com",
    "myworkdayjobs.com",
    "oraclecloud.com",
    "successfactors.com",
    "successfactors.eu",
    "icims.com",
    "phenompeople.com",
    "eightfold.ai",
    "darwinbox.in",
    "darwinbox.com",
    "zohorecruit.in",
    "zohorecruit.com",
    "rippling.com",
    "breezy.hr",
    "keka.com",
]

# High-signal early-career third-party job boards used strictly as controlled fallback.
FALLBACK_THIRD_PARTY_DOMAINS = [
    "wellfound.com",
    "internshala.com",
    "unstop.com",
    "instahyre.com",
    "cuvette.tech",
    "linkedin.com",
]
