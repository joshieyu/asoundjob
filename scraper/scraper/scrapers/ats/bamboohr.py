from __future__ import annotations

import asyncio
import re
from time import monotonic
from typing import TYPE_CHECKING, Any

from scraper.scrapers.base import BaseScraper, RawJob, company_budget, listing
from scraper.scrapers.fetch import fetch_json, parse_date

if TYPE_CHECKING:
    from scraper.models import Company

URL_PATTERN = re.compile(
    r"^https?://(?P<sub>[a-z0-9-]{1,63})\.bamboohr\.com/(?:careers|jobs)",
    re.IGNORECASE,
)

LIST_URL = "https://{sub}.bamboohr.com/careers/list"
DETAIL_URL = "https://{sub}.bamboohr.com/careers/{job_id}/detail"
MAX_DETAIL_FETCHES = 120
DETAIL_CONCURRENCY = 8
ENRICHMENT_BUDGET_FRACTION = 0.85


class BambooHRScraper(BaseScraper):
    name = "bamboohr"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "bamboohr":
            return True
        if not company.careers_url:
            return False
        return URL_PATTERN.match(company.careers_url.strip()) is not None

    @staticmethod
    def extract_slug(url: str) -> str | None:
        match = URL_PATTERN.match(url.strip())
        return match.group("sub") if match else None

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        start = monotonic()
        sub = company.ats_slug or self.extract_slug(company.careers_url or "")
        if not sub:
            raise ValueError(f"No bamboohr subdomain in {company.careers_url}")
        data = await asyncio.to_thread(
            fetch_json, LIST_URL.format(sub=sub), self.settings
        )
        jobs = listing()
        jobs.extend(parse_list(data, sub))
        deadline = start + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        await self._fetch_descriptions(jobs, sub, deadline)
        return jobs

    async def _fetch_descriptions(
        self, jobs: list[RawJob], sub: str, deadline: float | None = None
    ) -> None:
        sem = asyncio.Semaphore(min(self.settings.http_concurrency, DETAIL_CONCURRENCY))

        async def fetch_one(job: RawJob) -> None:
            if not job.external_id:
                return
            async with sem:
                if deadline is not None and monotonic() >= deadline:
                    return
                try:
                    detail = await asyncio.to_thread(
                        fetch_json,
                        DETAIL_URL.format(sub=sub, job_id=job.external_id),
                        self.settings,
                    )
                    apply_detail(job, detail)
                except Exception:
                    pass

        await asyncio.gather(*(fetch_one(j) for j in jobs[:MAX_DETAIL_FETCHES]))


def parse_list(data: Any, sub: str) -> list[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("Unexpected bamboohr payload: expected a dict")
    result = data.get("result")
    if not isinstance(result, list):
        raise ValueError("Unexpected bamboohr result field: expected a list")
    jobs: list[RawJob] = []
    for item in result:
        if not isinstance(item, dict):
            continue
        title = (item.get("jobOpeningName") or "").strip()
        if not title:
            continue
        job_id = str(item.get("id") or "").strip()
        if not job_id:
            continue
        url = f"https://{sub}.bamboohr.com/careers/{job_id}"
        location = _format_location(item.get("location")) or _format_location(
            item.get("atsLocation")
        )
        emp_label = item.get("employmentStatusLabel") or item.get("employmentType")
        job_type = _normalize_employment_type(emp_label)
        remote = bool(item.get("isRemote"))
        jobs.append(
            RawJob(
                title=title,
                url=url,
                external_id=job_id,
                location=location,
                description=None,
                job_type=job_type,
                posted_date=parse_date(item.get("datePosted")),
                remote_hint=remote,
            )
        )
    return jobs


def _format_location(loc: Any) -> str | None:
    if isinstance(loc, str):
        return loc.strip() or None
    if not isinstance(loc, dict):
        return None
    parts = [
        str(val).strip()
        for val in (
            loc.get("city"),
            loc.get("state"),
            loc.get("addressCountry") or loc.get("country"),
        )
        if val and str(val).strip()
    ]
    return ", ".join(dict.fromkeys(parts)) or None


def apply_detail(job: RawJob, detail: Any) -> None:
    if not isinstance(detail, dict):
        return
    result = detail.get("result")
    if not isinstance(result, dict):
        return
    opening = result.get("jobOpening")
    if not isinstance(opening, dict):
        return
    description = opening.get("description")
    compensation = opening.get("compensation")
    if isinstance(description, str) and description.strip():
        if isinstance(compensation, str) and compensation.strip():
            job.description = f"{description}\n\nCompensation: {compensation.strip()}"
        else:
            job.description = description
    elif isinstance(compensation, str) and compensation.strip():
        job.description = f"Compensation: {compensation.strip()}"
    if not job.location:
        job.location = _format_location(opening.get("location")) or _format_location(
            opening.get("atsLocation")
        )
    if job.posted_date is None:
        job.posted_date = parse_date(
            opening.get("datePosted") or opening.get("postedDate")
        )
    if not job.job_type:
        emp = opening.get("employmentStatusLabel") or opening.get("employmentType")
        job.job_type = _normalize_employment_type(emp if isinstance(emp, str) else None)
    if opening.get("isRemote"):
        job.remote_hint = True


def _extract_description(detail: dict[str, Any]) -> str | None:
    result = detail.get("result")
    if not isinstance(result, dict):
        return None
    job = result.get("jobOpening")
    if not isinstance(job, dict):
        return None
    return job.get("description")


def _normalize_employment_type(label: str | None) -> str | None:
    if not label:
        return None
    lower = label.lower().strip()
    mapping = {
        "full-time": "full-time",
        "full time": "full-time",
        "regular full time": "full-time",
        "part-time": "part-time",
        "part time": "part-time",
        "contractor": "contract",
        "contract": "contract",
        "temporary": "temporary",
        "internship": "internship",
    }
    return mapping.get(lower, lower.replace(" ", "-"))
