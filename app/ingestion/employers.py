"""Employer career pages with Vietnam offices: public ATS boards (Greenhouse, Lever, Ashby,
SmartRecruiters, Workday) and two company sites (CMC TS, VNG). Records are for local research;
public redistribution has not been established. No access controls are bypassed."""

import html
import json
import re
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.ingestion.sources import html_to_text

Record = dict[str, Any]
AGENT = {"User-Agent": "CareerLens local research/1.0"}

BOARDS = (
    ("greenhouse", "temus", "Temus"),
    ("greenhouse", "rightship", "RightShip"),
    ("lever", "Clearer", "Clearer.io"),
    ("lever", "keyloop", "Keyloop"),
    ("greenhouse", "axon", "Axon"),
    ("greenhouse", "thoughtworks", "Thoughtworks"),
    ("greenhouse", "agoda", "Agoda"),
    ("greenhouse", "binance", "Binance"),
    ("lever", "ninjavan", "Ninja Van"),
    ("lever", "lalamove", "Lalamove"),
    ("ashby", "skymavis", "Sky Mavis"),
    ("ashby", "airwallex", "Airwallex"),
    ("ashby", "hrs", "HRS"),
)
# SmartRecruiters filters by country server-side, so large employers stay cheap to fetch.
SMARTRECRUITERS = (
    ("BoschGroup", "Bosch"),
    ("Grab", "Grab"),
    ("Endava", "Endava"),
    ("Gameloft", "Gameloft"),
    ("Ubisoft2", "Ubisoft"),
)
# Workday tenants with Vietnam engineering offices: (host, tenant, site, company).
WORKDAY = (
    ("nab.wd3.myworkdayjobs.com", "nab", "nab_careers", "NAB Vietnam"),
    ("dxctechnology.wd1.myworkdayjobs.com", "dxctechnology", "DXCJobs", "DXC Technology"),
    ("marvell.wd1.myworkdayjobs.com", "marvell", "MarvellCareers", "Marvell"),
    ("microchip.wd5.myworkdayjobs.com", "microchiphr", "External", "Microchip"),
    ("nvidia.wd5.myworkdayjobs.com", "nvidia", "NVIDIAExternalCareerSite", "NVIDIA"),
    ("intel.wd1.myworkdayjobs.com", "intel", "External", "Intel"),
)
SMARTRECRUITERS_API = "https://api.smartrecruiters.com/v1/companies/{company}/postings"
BOARD_URLS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{board}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{board}",
}
BOARD_TERMS = {
    "greenhouse": "https://job-boards.greenhouse.io/{board}",
    "lever": "https://jobs.lever.co/{board}",
    "ashby": "https://jobs.ashbyhq.com/{board}",
}
VIETNAM = re.compile(
    r"\b(vietnam|viet nam|việt nam|ho chi minh|hcmc|saigon|hanoi|ha noi|hà nội|hồ chí minh|"
    r"da nang|đà nẵng)\b",
    re.I,
)
IT_ROLE = re.compile(
    r"\b(engineer|developer|devops|software|data|machine learning|ai|automation|"
    r"quality assurance|qa|ux/ui|technical|cybersecurity|security|sre|architect|"
    r"frontend|backend|full.?stack|android|ios|tester)\b",
    re.I,
)
# Titles that match an IT word but are not engineering roles ("Product Manager, Mobile").
NOT_IT = re.compile(r"\b(product manager|compliance|kyc|kyb|marketing|sales|recruit)", re.I)
CMC_ROLE = re.compile(
    r"data|engineer|developer|full.stack|technical.leader|architect|administrator|"
    r"trien.khai.phan.mem|tester|it.support|helpdesk|software|devops|\bai\b",
    re.I,
)
VNG_ROLE = re.compile(
    r"engineer|developer|software|devops|data (analyst|scientist|analytics|engineer)|\bai\b", re.I
)


def get(url: str, body: bytes | None = None) -> str:
    headers = {**AGENT, "Content-Type": "application/json"} if body is not None else AGENT
    with urlopen(Request(url, data=body, headers=headers), timeout=25) as response:
        payload: bytes = response.read()
    return payload.decode("utf-8", "replace")


def polite_get(url: str, body: bytes | None = None, attempts: int = 3) -> str:
    """GET/POST that waits out 429 rate limits, honouring Retry-After when it is sane."""
    for attempt in range(attempts):
        try:
            return get(url, body)
        except HTTPError as exc:
            if exc.code != 429 or attempt == attempts - 1:
                raise
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            wait = int(retry_after) if retry_after and retry_after.isdigit() else 10 * (attempt + 1)
            time.sleep(min(wait, 60))
    raise AssertionError("unreachable")


def normalize_posting(provider: str, row: Record) -> tuple[str, str, str, str | None]:
    """Return title, location, plain description and public URL for one ATS posting."""
    if provider == "greenhouse":
        return (
            row.get("title") or "",
            (row.get("location") or {}).get("name") or "",
            html_to_text(html.unescape(row.get("content") or "")),
            row.get("absolute_url"),
        )
    if provider == "lever":
        sections = "\n".join(
            (section.get("text") or "") + "\n" + html_to_text(section.get("content") or "")
            for section in row.get("lists", [])
        )
        content = "\n".join(
            (row.get("descriptionPlain") or "", sections, row.get("additionalPlain") or "")
        )
        return (
            row.get("text") or "",
            (row.get("categories") or {}).get("location") or "",
            content,
            row.get("hostedUrl"),
        )
    locations = [row.get("location") or ""] + [
        item.get("location") or "" for item in row.get("secondaryLocations") or []
    ]
    content = row.get("descriptionPlain") or html_to_text(row.get("descriptionHtml") or "")
    return row.get("title") or "", " / ".join(filter(None, locations)), content, row.get("jobUrl")


def ats_boards(fetched: str, counts: dict[str, int | str]) -> list[Record]:
    records: list[Record] = []
    for provider, board, company in BOARDS:
        try:
            data = json.loads(get(BOARD_URLS[provider].format(board=board)))
            jobs = data.get("jobs", []) if isinstance(data, dict) else data
            added = 0
            for row in jobs:
                if provider == "ashby" and not row.get("isListed", True):
                    continue
                title, location, content, source_url = normalize_posting(provider, row)
                if not title or not VIETNAM.search(location) or not IT_ROLE.search(title):
                    continue
                if NOT_IT.search(title) or not content.strip() or not source_url:
                    continue
                records.append(
                    {
                        "source": "employer_ats",
                        "source_job_id": f"{provider}:{board}:{row['id']}",
                        "source_url": source_url,
                        "source_terms_url": BOARD_TERMS[provider].format(board=board),
                        "title": title,
                        "company": company,
                        "location": location[:500],
                        "description": content,
                        "fetched_at": fetched,
                        "raw_payload": {
                            "provider": provider,
                            "board": board,
                            "verified_country": "VN",
                            "source_record": row,
                        },
                    }
                )
                added += 1
            counts[company] = added
        except (OSError, ValueError, KeyError) as exc:
            counts[company] = type(exc).__name__
        time.sleep(1)
    return records


def smartrecruiters_posting(company: str, row: Record) -> tuple[str, str]:
    """Return the location and plain description of one SmartRecruiters posting detail."""
    location = row.get("location") or {}
    place = ", ".join(
        part for part in (location.get("city"), location.get("region"), "Vietnam") if part
    )
    sections = (row.get("jobAd") or {}).get("sections") or {}
    text = "\n\n".join(
        (section.get("title") or "") + "\n" + html_to_text(section.get("text") or "")
        for key in ("jobDescription", "qualifications", "additionalInformation")
        if (section := sections.get(key)) and section.get("text")
    )
    return place, text


def smartrecruiters_jobs(fetched: str, counts: dict[str, int | str]) -> list[Record]:
    records: list[Record] = []
    for slug, company in SMARTRECRUITERS:
        try:
            listing: list[Record] = []
            offset = 0
            while offset < 1000:
                page = json.loads(
                    get(
                        SMARTRECRUITERS_API.format(company=slug)
                        + f"?country=vn&limit=100&offset={offset}"
                    )
                )
                listing += page.get("content", [])
                offset += 100
                if offset >= int(page.get("totalFound", 0)):
                    break
            added = 0
            for summary in listing:
                title = summary.get("name") or ""
                if not IT_ROLE.search(title) or NOT_IT.search(title):
                    continue
                detail = json.loads(get(summary["ref"]))
                location, content = smartrecruiters_posting(company, detail)
                if not content.strip() or not detail.get("postingUrl"):
                    continue
                records.append(
                    {
                        "source": "employer_ats",
                        "source_job_id": f"smartrecruiters:{slug}:{summary['id']}",
                        "source_url": detail["postingUrl"],
                        "source_terms_url": f"https://jobs.smartrecruiters.com/{slug}",
                        "title": title,
                        "company": company,
                        "location": location[:500],
                        "description": content,
                        "published_at": summary.get("releasedDate"),
                        "fetched_at": fetched,
                        "raw_payload": {
                            "provider": "smartrecruiters",
                            "board": slug,
                            "verified_country": "VN",
                            "source_record": {
                                key: detail.get(key)
                                for key in (
                                    "id",
                                    "name",
                                    "location",
                                    "experienceLevel",
                                    "typeOfEmployment",
                                    "function",
                                    "releasedDate",
                                )
                            },
                        },
                    }
                )
                added += 1
                time.sleep(0.2)
            counts[company] = added
        except (OSError, ValueError, KeyError) as exc:
            counts[company] = type(exc).__name__
        time.sleep(1)
    return records


def workday_jobs(fetched: str, counts: dict[str, int | str]) -> list[Record]:
    """Search each tenant for Vietnam, then keep IT postings whose country is Vietnam."""
    records: list[Record] = []
    for host, tenant, site, company in WORKDAY:
        api = f"https://{host}/wday/cxs/{tenant}/{site}"
        try:
            listing: list[Record] = []
            offset, total = 0, 1
            while offset < min(total, 400):
                body = {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": "Vietnam"}
                page = json.loads(polite_get(api + "/jobs", json.dumps(body).encode()))
                # Workday reports the total only on the first page.
                total = int(page.get("total") or total) if offset == 0 else total
                listing += page.get("jobPostings", [])
                offset += 20
                time.sleep(1)
            added = failed = 0
            for summary in listing:
                title = summary.get("title") or ""
                path = summary.get("externalPath") or ""
                if not path or not IT_ROLE.search(title) or NOT_IT.search(title):
                    continue
                time.sleep(1.5)  # Workday rate-limits detail pages aggressively.
                try:
                    info = json.loads(polite_get(api + path)).get("jobPostingInfo") or {}
                except (OSError, ValueError):
                    failed += 1  # One unreadable posting must not drop the employer.
                    continue
                country = (info.get("country") or {}).get("descriptor") or ""
                location = info.get("location") or ""
                if country != "Vietnam" and not VIETNAM.search(location):
                    continue
                content = html_to_text(info.get("jobDescription") or "")
                if not content.strip() or not info.get("externalUrl"):
                    continue
                records.append(
                    {
                        "source": "employer_ats",
                        "source_job_id": f"workday:{tenant}:{info.get('jobReqId') or info['id']}",
                        "source_url": info["externalUrl"],
                        "source_terms_url": f"https://{host}/{site}",
                        "title": title,
                        "company": company,
                        "location": location[:500],
                        "description": content,
                        # Workday gives a bare date; the schema requires a timezone.
                        "published_at": f"{info['startDate']}T00:00:00Z"
                        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", info.get("startDate") or "")
                        else None,
                        "fetched_at": fetched,
                        "raw_payload": {
                            "provider": "workday",
                            "board": tenant,
                            "verified_country": "VN",
                            "source_record": {
                                key: info.get(key)
                                for key in ("id", "jobReqId", "location", "startDate", "timeType")
                            },
                        },
                    }
                )
                added += 1
            counts[company] = added if not failed else f"{added} ({failed} failed)"
        except (OSError, ValueError, KeyError) as exc:
            counts[company] = type(exc).__name__
        time.sleep(2)
    return records


class CmcDetail(HTMLParser):
    """Collects the job title and article text from a CMC TS job page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.collect = False
        self.in_title = False
        self.title_parts: list[str] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = (dict(attrs).get("class") or "").split()
        if tag == "h1" and "detail-title" in classes:
            self.in_title = True
        if tag == "div" and "detail-article" in classes:
            self.collect = True
            self.depth = 1
        elif self.collect and tag == "div":
            self.depth += 1
        if self.collect and tag in {"p", "li", "br", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "h1":
            self.in_title = False
        if self.collect and tag == "div":
            self.depth -= 1
            if not self.depth:
                self.collect = False
        if self.collect and tag in {"p", "li", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.collect:
            self.parts.append(data)


def cmc_jobs(fetched: str) -> list[Record]:
    base = "https://careers.cmcts.com.vn"
    rows: list[Record] = []
    links = dict.fromkeys(re.findall(r"/job/[a-z0-9.-]+-\d+", get(base + "/jobs")))
    for path in links:
        if not CMC_ROLE.search(path):
            continue
        try:
            row = cmc_job(base, path, fetched)
        except (OSError, ValueError):
            row = None
        if row is not None:
            rows.append(row)
        time.sleep(0.5)
    return rows


def cmc_job(base: str, path: str, fetched: str) -> Record | None:
    page = get(base + path)
    detail = CmcDetail()
    detail.feed(page)
    title = "".join(detail.title_parts).strip()
    description = "".join(detail.parts).strip()
    deadline = re.search(r'"validThrough"\s*:\s*"(\d{4}-\d{2}-\d{2})"', page)
    if not title or not description or not deadline:
        return None
    if date.fromisoformat(deadline.group(1)) < date.today():
        return None
    marker = title.upper()
    location = (
        "Hồ Chí Minh, Việt Nam"
        if "[HCM]" in marker
        else "Hà Nội, Việt Nam"
        if "[HN]" in marker
        else None
    )
    return {
        "source": "employer_ats",
        "source_job_id": "cmcts:" + path.rsplit("-", 1)[-1],
        "source_url": base + path,
        "source_terms_url": base + "/",
        "title": title,
        "company": "CMC Technology & Solution",
        "location": location,
        "description": description,
        "fetched_at": fetched,
        "raw_payload": {
            "provider": "CMC TS",
            "verified_country": "VN",
            "application_deadline": deadline.group(1),
        },
    }


VNG_DETAIL = "https://career.vng.com.vn/vi/tim-kiem-viec-lam/chi-tiet/"
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def vng_detail(slug: str) -> str | None:
    """Full description from the job page: the listing only carries a flattened excerpt."""
    match = NEXT_DATA.search(get(VNG_DETAIL + slug))
    if not match:
        return None
    job = json.loads(match.group(1))["props"]["pageProps"].get("job_data") or {}
    # The UI already titles the block "Mô tả công việc"; only the requirements need a heading.
    description = html_to_text(job.get("description") or "")
    requirement = html_to_text(job.get("requirement") or "")
    parts = [description, f"Yêu cầu công việc\n{requirement}" if requirement else ""]
    return "\n\n".join(part for part in parts if part) or None


def vng_jobs(fetched: str) -> list[Record]:
    rows: list[Record] = []
    for page_number in range(1, 8):
        page = get(f"https://career.vng.com.vn/vi/tim-kiem-viec-lam?page={page_number}")
        match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page)
        if not match:
            break
        data = json.loads(match.group(1))["props"]["pageProps"]
        for job in data["jobs"]:
            if job.get("job_family") not in {"Tech", "Data"} and not VNG_ROLE.search(
                job.get("title", "")
            ):
                continue
            location = job.get("location") or ""
            if not any(city in location.casefold() for city in ["hồ chí minh", "hà nội"]):
                continue
            try:
                description = vng_detail(job["slug"]) or ""
            except (OSError, ValueError, KeyError):
                description = ""
            time.sleep(0.5)
            # Fall back to the flattened listing excerpt when the detail page is unavailable.
            description = description or html_to_text(job.get("description") or "")
            if not description:
                continue
            rows.append(
                {
                    "source": "employer_ats",
                    "source_job_id": "vng:" + str(job["job_id"]),
                    "source_url": VNG_DETAIL + job["slug"],
                    "source_terms_url": "https://career.vng.com.vn/",
                    "title": job["title"],
                    "company": "VNG",
                    "location": location,
                    "description": description,
                    "fetched_at": fetched,
                    "raw_payload": {
                        "provider": "VNG Careers",
                        "verified_country": "VN",
                        "source_record": job,
                    },
                }
            )
        if page_number >= int(data.get("pages", page_number)):
            break
        time.sleep(0.5)
    return rows


def fetch_employers() -> tuple[list[Record], dict[str, int | str]]:
    """Fetch every employer source; one failing site only zeroes its own count."""
    fetched = datetime.now(UTC).isoformat()
    counts: dict[str, int | str] = {}
    records = ats_boards(fetched, counts)
    records += smartrecruiters_jobs(fetched, counts)
    records += workday_jobs(fetched, counts)
    sites: dict[str, Callable[[str], list[Record]]] = {"CMC TS": cmc_jobs, "VNG": vng_jobs}
    for name, fetch in sites.items():
        try:
            rows = fetch(fetched)
            counts[name] = len(rows)
            records.extend(rows)
        except (OSError, ValueError, KeyError) as exc:
            counts[name] = type(exc).__name__
    return records, counts
