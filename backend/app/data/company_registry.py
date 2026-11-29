"""Curated employers whose official career domains are searched before aggregators.

Domains are search targets, not claims that every employer uses a public ATS API.
The search engine must still verify that each returned URL belongs to the employer.
"""

TARGET_COMPANIES = [
    {"name": "Tata Consultancy Services", "aliases": ["TCS"], "domain": "tcs.com", "careers_url": "https://www.tcs.com/careers"},
    {"name": "Tata Technologies", "domain": "tatatechnologies.com", "careers_url": "https://www.tatatechnologies.com/careers/"},
    {"name": "Tata Elxsi", "domain": "tataelxsi.com", "careers_url": "https://www.tataelxsi.com/careers"},
    {"name": "Tata Motors", "domain": "tatamotors.com", "careers_url": "https://www.tatamotors.com/careers/"},
    {"name": "Accenture", "domain": "accenture.com", "careers_url": "https://www.accenture.com/in-en/careers"},
    {"name": "Infosys", "domain": "infosys.com", "careers_url": "https://career.infosys.com/"},
    {"name": "Wipro", "domain": "wipro.com", "careers_url": "https://careers.wipro.com/"},
    {"name": "Capgemini", "domain": "capgemini.com", "careers_url": "https://www.capgemini.com/careers/"},
    {"name": "Cognizant", "domain": "cognizant.com", "careers_url": "https://careers.cognizant.com/"},
    {"name": "HCLTech", "aliases": ["HCL"], "domain": "hcltech.com", "careers_url": "https://www.hcltech.com/careers"},
    {"name": "Tech Mahindra", "domain": "techmahindra.com", "careers_url": "https://www.techmahindra.com/careers/"},
    {"name": "LTIMindtree", "aliases": ["LTI Mindtree"], "domain": "ltimindtree.com", "careers_url": "https://www.ltimindtree.com/careers/"},
    {"name": "Persistent Systems", "domain": "persistent.com", "careers_url": "https://www.persistent.com/careers/"},
    {"name": "Amazon", "domain": "amazon.jobs", "careers_url": "https://www.amazon.jobs/en/locations/india"},
    {"name": "Microsoft", "domain": "careers.microsoft.com", "careers_url": "https://careers.microsoft.com/"},
    {"name": "Google", "domain": "careers.google.com", "careers_url": "https://www.google.com/about/careers/applications/"},
    {"name": "IBM", "domain": "ibm.com", "careers_url": "https://www.ibm.com/careers"},
    {"name": "Deloitte", "domain": "deloitte.com", "careers_url": "https://www.deloitte.com/global/en/careers.html"},
    {"name": "EY", "domain": "ey.com", "careers_url": "https://www.ey.com/en_in/careers"},
    {"name": "PwC", "domain": "pwc.com", "careers_url": "https://www.pwc.in/careers.html"},
    {"name": "KPMG", "domain": "kpmg.com", "careers_url": "https://kpmg.com/in/en/home/careers.html"},
    {"name": "Zoho", "domain": "zohocorp.com", "careers_url": "https://www.zoho.com/careers.html"},
    {"name": "Freshworks", "domain": "freshworks.com", "careers_url": "https://www.freshworks.com/company/careers/"},
    {"name": "PhonePe", "domain": "phonepe.com", "careers_url": "https://www.phonepe.com/careers/"},
    {"name": "Flipkart", "domain": "flipkartcareers.com", "careers_url": "https://www.flipkartcareers.com/"},
    {"name": "Swiggy", "domain": "swiggy.com", "careers_url": "https://careers.swiggy.com/"},
    {"name": "Razorpay", "domain": "razorpay.com", "careers_url": "https://razorpay.com/jobs/"},
]

AGGREGATOR_DOMAINS = {
    "linkedin.com", "internshala.com", "indeed.com", "naukri.com",
    "glassdoor.com", "foundit.in", "wellfound.com", "shine.com",
}

# Public ATS hosts used by employers. A result on one of these hosts is attributed
# to a target employer only when its title/snippet also names that employer.
PUBLIC_ATS_DOMAINS = [
    "myworkdayjobs.com", "jobs.smartrecruiters.com", "oraclecloud.com",
    "successfactors.com", "successfactors.eu", "icims.com", "phenompeople.com",
]
