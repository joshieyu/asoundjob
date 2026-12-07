from __future__ import annotations

import asyncio
import re
from time import monotonic
from typing import TYPE_CHECKING

from scraper.scrapers.base import BaseScraper, RawJob, ScrapeError, company_budget, listing
from scraper.scrapers.fetch import fetch_html, parse_date

if TYPE_CHECKING:
    from scraper.models import Company

URL_PATTERN = re.compile(
    r"^https?://(?:apply\.workable\.com/(?P<path_slug>[^/?#]{1,120})"
    r"|(?P<sub_slug>[a-z0-9-]{1,63})\.workable\.com)",
    re.IGNORECASE,
)

JOBS_MD_PATH = "https://apply.workable.com/{slug}/jobs.md"
DETAIL_MD_PATH = "https://apply.workable.com/{slug}/jobs/view/{job_id}.md"
PUBLIC_JOB_URL = "https://apply.workable.com/{slug}/j/{job_id}"

MAX_DETAIL_FETCHES = 150
DETAIL_CONCURRENCY = 8
ENRICHMENT_BUDGET_FRACTION = 0.85
MIN_ANNUAL_SALARY = 10_000
MAX_ANNUAL_SALARY = 5_000_000

TABLE_ROW = re.compile(
    r"^\|\s{0,4}(?P<title>[^|\n]{1,200})\|[^|\n]{0,120}\|(?P<location>[^|\n]{0,160})\|"
    r"(?P<job_type>[^|\n]{0,80})\|(?P<salary>[^|\n]{0,80})\|(?P<posted>[^|\n]{0,60})\|"
    r"\s{0,4}\[View\]\((?P<url>[^)\s]{1,500})\)",
    re.MULTILINE,
)

WORKABLE_MD_MARKER_RE = re.compile(
    r"(?:^\|\s{0,4}Title\s{0,4}\||Powered by \[Workable\]|All Open Positions)",
    re.IGNORECASE | re.MULTILINE,
)
WORKPLACE_REMOTE_RE = re.compile(r"\*\*Workplace:\*\*\s{0,4}remote\b", re.IGNORECASE)
FOOTER_RE = re.compile(
    r"\n---\s{0,4}\nPowered by \[Workable\].{0,500}$", re.IGNORECASE | re.DOTALL
)
JOB_ID_RE = re.compile(r"/(?:jobs/view|j)/([A-F0-9]{4,32})(?:\.md)?", re.IGNORECASE)
SALARY_MD_RE = re.compile(
    r"(?P<curr>[A-Z]{3})\s{0,4}(?P<min>[\d,]{1,12})\s{0,4}[–-]\s{0,4}(?P<max>[\d,]{1,12})"
)


class WorkableScraper(BaseScraper):
    name = "workable"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "workable":
            return True
        if not company.careers_url:
            return False
        return URL_PATTERN.match(company.careers_url.strip()) is not None

    @staticmethod
    def extract_slug(url: str) -> str | None:
        match = URL_PATTERN.match(url.strip())
        if not match:
            return None
        slug = match.group("path_slug") or match.group("sub_slug")
        if not slug:
            return None
        cleaned = slug.rstrip("/")
        if cleaned.lower() == "j":
            return None
        return cleaned

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        start = monotonic()
        slug = company.ats_slug or self.extract_slug(company.careers_url or "")
        if not slug:
            raise ValueError(f"No workable slug in {company.careers_url}")
        md = await asyncio.to_thread(
            fetch_html, JOBS_MD_PATH.format(slug=slug), self.settings
        )
        jobs = listing()
        jobs.extend(parse_jobs_md(md, slug))
        deadline = start + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        await self._fetch_descriptions(jobs, slug, deadline)
        return jobs

    async def _fetch_descriptions(
        self, jobs: list[RawJob], slug: str, deadline: float | None = None
    ) -> None:
        sem = asyncio.Semaphore(min(self.settings.http_concurrency, DETAIL_CONCURRENCY))

        async def fetch_one(job: RawJob) -> None:
            job_id = job.external_id
            if not job_id:
                return
            async with sem:
                if deadline is not None and monotonic() >= deadline:
                    return
                try:
                    detail = await asyncio.to_thread(
                        fetch_html,
                        DETAIL_MD_PATH.format(slug=slug, job_id=job_id),
                        self.settings,
                    )
                    job.description = _extract_description(detail)
                    if WORKPLACE_REMOTE_RE.search(detail):
                        job.remote_hint = True
                except Exception:
                    pass

        await asyncio.gather(*(fetch_one(j) for j in jobs[:MAX_DETAIL_FETCHES]))


def parse_jobs_md(md: str, slug: str) -> list[RawJob]:
    jobs: list[RawJob] = []
    for m in TABLE_ROW.finditer(md):
        title = m.group("title").strip()
        url = m.group("url").strip()
        if not title or not url:
            continue
        location = m.group("location").strip() or None
        if location == "—":
            location = None
        job_type = m.group("job_type").strip() or None
        if job_type == "—":
            job_type = None
        salary_text = m.group("salary").strip()
        salary_min, salary_max, currency = _parse_salary(salary_text)
        posted = m.group("posted").strip()
        posted_date = parse_date(posted) if posted and posted != "—" else None
        job_id = _extract_job_id(url)
        jobs.append(
            RawJob(
                title=title,
                url=_public_url(slug, job_id, url),
                external_id=job_id,
                location=location,
                description=None,
                job_type=_normalize_job_type(job_type),
                posted_date=posted_date,
                salary_min=salary_min,
                salary_max=salary_max,
                salary_currency=currency,
            )
        )
    if not jobs and not WORKABLE_MD_MARKER_RE.search(md):
        raise ScrapeError(f"Unexpected workable jobs.md response for {slug}")
    return jobs


def _public_url(slug: str, job_id: str | None, fallback: str) -> str:
    if not job_id:
        return fallback
    return PUBLIC_JOB_URL.format(slug=slug, job_id=job_id)


def _extract_job_id(url: str) -> str | None:
    m = JOB_ID_RE.search(url)
    return m.group(1) if m else None


def _extract_description(md: str) -> str:
    parts = md.split("## Description", 1)
    if len(parts) == 2:
        body = FOOTER_RE.sub("", parts[1])
        body = re.sub(r"Powered by \[[^\n]{0,200}$", "", body)
        return body.strip()
    idx = md.find("\n## ")
    if idx >= 0:
        return FOOTER_RE.sub("", md[idx:]).strip()
    return FOOTER_RE.sub("", md).strip()


def _parse_salary(text: str) -> tuple[int | None, int | None, str | None]:
    text = text.strip()
    if not text or text == "—":
        return None, None, None
    m = SALARY_MD_RE.match(text)
    if m:
        currency = m.group("curr")
        smin = int(m.group("min").replace(",", ""))
        smax = int(m.group("max").replace(",", ""))
        if MIN_ANNUAL_SALARY <= smin <= smax <= MAX_ANNUAL_SALARY:
            return smin, smax, currency
    return None, None, None


def _normalize_job_type(text: str | None) -> str | None:
    if not text:
        return None
    lower = text.lower().strip()
    mapping = {
        "full-time": "full-time",
        "part-time": "part-time",
        "contract": "contract",
        "contractor": "contract",
        "internship": "internship",
        "temporary": "temporary",
    }
    return mapping.get(lower, lower.replace(" ", "-"))
