from __future__ import annotations

import asyncio
import logging
import re
from time import monotonic
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from scraper.countries import expand_ambiguous_country_code
from scraper.scrapers.base import (
    BaseScraper,
    RawJob,
    company_budget,
    listing,
    mark_partial,
)
from scraper.scrapers.fetch import fetch_json, parse_date

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

CID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

LIST_URL = (
    "https://workforcenow.adp.com/mascsr/default/careercenter/public/events/"
    "staffing/v1/job-requisitions?cid={cid}&$top={top}&$skip={skip}"
)
DETAIL_URL = (
    "https://workforcenow.adp.com/mascsr/default/careercenter/public/events/"
    "staffing/v1/job-requisitions/{item_id}?cid={cid}"
)
JOB_URL = (
    "https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html"
    "?cid={cid}&ccId={cc_id}&type={board_type}&lang=en_US&jobId={item_id}"
)
DEFAULT_CC_ID = "19000101_000001"
DEFAULT_BOARD_TYPE = "MP"
PAGE_SIZE = 100
MAX_PAGES = 10
MAX_DETAIL_FETCHES = 100
DETAIL_CONCURRENCY = 12
ENRICHMENT_BUDGET_FRACTION = 0.85


class AdpScraper(BaseScraper):
    name = "adp"

    def can_handle(self, company: Company) -> bool:
        if not company.careers_url:
            return False
        url = company.careers_url.strip()
        if urlsplit(url).netloc.lower() != "workforcenow.adp.com":
            return False
        return self.extract_slug(url) is not None

    @staticmethod
    def extract_slug(url: str) -> str | None:
        query = urlsplit(url.strip()).query
        values = parse_qs(query).get("cid")
        if not values:
            return None
        cid = values[0]
        return cid if CID_RE.match(cid) else None

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        start = monotonic()
        careers_url = (company.careers_url or "").strip()
        cid = company.ats_slug or self.extract_slug(careers_url)
        if not cid or not CID_RE.match(cid):
            raise ValueError(f"No adp cid in {company.careers_url}")
        params = parse_qs(urlsplit(careers_url).query)
        cc_id = (params.get("ccId") or [DEFAULT_CC_ID])[0] or DEFAULT_CC_ID
        board_type = (params.get("type") or [DEFAULT_BOARD_TYPE])[0] or DEFAULT_BOARD_TYPE
        jobs = await self._fetch_all(cid, cc_id, board_type)
        deadline = start + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        await self._fetch_descriptions(jobs, cid, deadline)
        return jobs

    async def _fetch_all(
        self,
        cid: str,
        cc_id: str = DEFAULT_CC_ID,
        board_type: str = DEFAULT_BOARD_TYPE,
    ) -> list[RawJob]:
        jobs = listing()
        skip = 0
        for _ in range(MAX_PAGES):
            url = LIST_URL.format(cid=cid, top=PAGE_SIZE, skip=skip)
            data = await asyncio.to_thread(fetch_json, url, self.settings)
            items = requisitions(data)
            if not items:
                break
            for item in items:
                parsed = parse_requisition(item, cid, cc_id, board_type)
                if parsed is not None:
                    jobs.append(parsed)
            skip += len(items)
            meta = data.get("meta") if isinstance(data, dict) else None
            total = meta.get("totalNumber") if isinstance(meta, dict) else None
            if isinstance(total, int) and skip >= total:
                break
            if not isinstance(total, int) and len(items) < PAGE_SIZE:
                break
        else:
            logger.info("adp: hit MAX_PAGES=%d cap for cid=%s", MAX_PAGES, cid)
            mark_partial(f"adp: hit MAX_PAGES={MAX_PAGES} cap")
        return jobs

    async def _fetch_descriptions(
        self, jobs: list[RawJob], cid: str, deadline: float | None = None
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
                        DETAIL_URL.format(item_id=job.external_id, cid=cid),
                        self.settings,
                    )
                    job.description = extract_description(detail)
                except Exception:
                    pass

        await asyncio.gather(*(fetch_one(j) for j in jobs[:MAX_DETAIL_FETCHES]))


def requisitions(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        raise ValueError("Unexpected adp payload: expected a dict")
    if "jobRequisitions" not in data:
        raise ValueError("Unexpected adp payload: missing jobRequisitions")
    items = data["jobRequisitions"]
    if not isinstance(items, list):
        raise ValueError("Unexpected adp jobRequisitions field: expected a list")
    return items


def parse_requisition(
    item: dict[str, Any],
    cid: str,
    cc_id: str = DEFAULT_CC_ID,
    board_type: str = DEFAULT_BOARD_TYPE,
) -> RawJob | None:
    title = (item.get("requisitionTitle") or "").strip()
    item_id = item.get("itemID")
    if not title or not item_id:
        return None
    return RawJob(
        title=title,
        url=JOB_URL.format(
            cid=cid, cc_id=cc_id, board_type=board_type, item_id=item_id
        ),
        external_id=str(item_id),
        location=format_location(item.get("requisitionLocations")),
        description=None,
        posted_date=parse_date(item.get("postDate")),
    )


def format_location(locations: Any) -> str | None:
    if not isinstance(locations, list) or not locations:
        return None
    places: list[str] = []
    for entry in locations[:20]:
        if not isinstance(entry, dict):
            continue
        address = entry.get("address")
        if not isinstance(address, dict):
            continue
        city = str(address.get("cityName") or "").strip()
        sub = address.get("countrySubdivisionLevel1")
        state = (
            str(sub.get("codeValue") or sub.get("shortName") or "").strip()
            if isinstance(sub, dict)
            else ""
        )
        raw_country = str(address.get("countryCode") or "").strip()
        country = expand_ambiguous_country_code(raw_country) or raw_country
        parts = [p for p in (city, state, country) if p]
        label = ", ".join(dict.fromkeys(parts))
        if label and label not in places:
            places.append(label)
    return "; ".join(places) or None


def extract_description(detail: Any) -> str | None:
    if not isinstance(detail, dict):
        return None
    raw_html = detail.get("requisitionDescription")
    if not raw_html:
        return None
    text = BeautifulSoup(raw_html, "html.parser").get_text(" ", strip=True)
    return text or None
