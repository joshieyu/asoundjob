from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING, Any

from scraper.scrapers.base import BaseScraper, RawJob
from scraper.scrapers.fetch import fetch_json, parse_date

if TYPE_CHECKING:
    from scraper.models import Company

URL_PATTERN = re.compile(
    r"^https?://(?P<slug>[a-z0-9-]{1,63})\.recruitee\.com",
    re.IGNORECASE,
)

API_URL = "https://{slug}.recruitee.com/api/offers"
PERIOD_MULTIPLIERS = {
    "yearly": 1,
    "annual": 1,
    "annually": 1,
    "year": 1,
    "hourly": 2080,
    "hour": 2080,
}
MIN_ANNUAL_SALARY = 10_000
MAX_ANNUAL_SALARY = 5_000_000


class RecruiteeScraper(BaseScraper):
    name = "recruitee"

    def can_handle(self, company: Company) -> bool:
        if getattr(company, "ats_type", None) == "recruitee":
            return True
        if not company.careers_url:
            return False
        return URL_PATTERN.match(company.careers_url.strip()) is not None

    @staticmethod
    def extract_slug(url: str) -> str | None:
        match = URL_PATTERN.match(url.strip())
        return match.group("slug") if match else None

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        slug = company.ats_slug or self.extract_slug(company.careers_url or "")
        if not slug:
            raise ValueError(f"No recruitee slug in {company.careers_url}")
        data = await asyncio.to_thread(
            fetch_json, API_URL.format(slug=slug), self.settings
        )
        return parse_offers(data)


def parse_offers(data: Any) -> list[RawJob]:
    if not isinstance(data, dict):
        raise ValueError("Unexpected recruitee payload: expected a dict")
    offers = data.get("offers")
    if not isinstance(offers, list):
        raise ValueError("Unexpected recruitee offers field: expected a list")
    jobs: list[RawJob] = []
    for item in offers:
        if not isinstance(item, dict):
            continue
        title = (item.get("title") or "").strip()
        url = item.get("careers_url") or item.get("url") or ""
        if not title or not url:
            continue
        location = _format_location(item)
        desc_parts = [
            str(item.get(field) or "").strip()
            for field in ("description", "requirements")
            if item.get(field) and str(item.get(field) or "").strip()
        ]
        description = "\n\n".join(desc_parts) if desc_parts else None
        emp_code = item.get("employment_type_code")
        job_type = _normalize_employment_type(emp_code)
        remote = bool(item.get("remote"))
        salary_obj = item.get("salary") or {}
        salary_min, salary_max, salary_currency = _parse_salary(salary_obj)
        salary_text = _format_salary(salary_obj)
        if salary_text and description:
            description = f"{description}\n\nSalary: {salary_text}"
        elif salary_text:
            description = f"Salary: {salary_text}"
        jobs.append(
            RawJob(
                title=title,
                url=url,
                external_id=str(item["id"]) if item.get("id") else item.get("slug"),
                location=location,
                description=description,
                job_type=job_type,
                posted_date=parse_date(item.get("published_at")),
                remote_hint=remote,
                salary_min=salary_min,
                salary_max=salary_max,
                salary_currency=salary_currency,
            )
        )
    return jobs


def _format_location(item: dict[str, Any]) -> str | None:
    parts = [
        str(item.get(field) or "").strip()
        for field in ("city", "state_name", "country")
        if item.get(field) and str(item.get(field) or "").strip()
    ]
    if parts:
        return ", ".join(dict.fromkeys(parts))
    fallback = item.get("location")
    return str(fallback).strip() if isinstance(fallback, str) and fallback.strip() else None


def _parse_salary(salary_obj: Any) -> tuple[int | None, int | None, str | None]:
    if not isinstance(salary_obj, dict):
        return None, None, None
    period = str(salary_obj.get("period") or "yearly").strip().lower()
    multiplier = PERIOD_MULTIPLIERS.get(period)
    if multiplier is None:
        return None, None, None
    low = _annual(salary_obj.get("min"), multiplier)
    high = _annual(salary_obj.get("max"), multiplier)
    if low is None and high is None:
        return None, None, None
    if low is not None and high is not None and high < low:
        return None, None, None
    currency_raw = salary_obj.get("currency")
    currency = (
        currency_raw.strip().upper()
        if isinstance(currency_raw, str) and currency_raw.strip()
        else None
    )
    return low, high, currency


def _annual(value: Any, multiplier: int) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(str(value).replace(",", "").strip())
    except ValueError:
        return None
    if num <= 0:
        return None
    annual = int(round(num * multiplier))
    return annual if MIN_ANNUAL_SALARY <= annual <= MAX_ANNUAL_SALARY else None


def _format_salary(salary_obj: Any) -> str:
    if not isinstance(salary_obj, dict):
        return ""
    smin = _amount(salary_obj.get("min"))
    smax = _amount(salary_obj.get("max"))
    currency = salary_obj.get("currency") or ""
    if not smin and not smax:
        return ""
    parts: list[str] = []
    if currency:
        parts.append(currency)
    if smin and smax:
        parts.append(f"{smin}–{smax}")
    else:
        parts.append(smin or smax)
    return " ".join(parts)


def _amount(value: Any) -> str:
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return ""
    if number <= 0:
        return ""
    if number.is_integer():
        return f"{int(number):,}"
    return f"{number:,.2f}"


def _normalize_employment_type(code: str | None) -> str | None:
    if not code:
        return None
    lower = code.lower().strip()
    mapping = {
        "full_time": "full-time",
        "fulltime": "full-time",
        "part_time": "part-time",
        "parttime": "part-time",
        "contract": "contract",
        "temporary": "temporary",
        "internship": "internship",
    }
    return mapping.get(lower, lower.replace(" ", "-"))
