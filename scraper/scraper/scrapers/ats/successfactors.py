from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, datetime
from time import monotonic
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from scraper.scrapers.ats.workday import AUDIO_TITLE_RE
from scraper.scrapers.base import (
    BaseScraper,
    RawJob,
    ScrapeError,
    company_budget,
    listing,
    mark_partial,
)
from scraper.scrapers.detail_enrichment import (
    apply_structured_detail,
    microdata_location,
)
from scraper.scrapers.fetch import FetchError, fetch_html, parse_date, post_json
from scraper.scrapers.http_scraper import extract_description

if TYPE_CHECKING:
    from scraper.models import Company

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(
    r"^https?://(?P<host>[^/]{1,253})/"
    r"(?:search/?(?:\?[^\s]{0,2000})?"
    r"|go/(?P<board>[A-Za-z0-9][A-Za-z0-9_-]{0,98})/(?P<board_id>\d{1,20})/?(?:\?[^\s]{0,2000})?)"
    r"$",
    re.IGNORECASE,
)

PREFIXED_URL_PATTERN = re.compile(
    r"^https?://(?P<host>[^/]{1,253})"
    r"(?P<prefix>/[A-Za-z0-9_-]{1,64})/"
    r"(?:search/?(?:\?[^\s]{0,2000})?"
    r"|go/(?P<board>[A-Za-z0-9][A-Za-z0-9_-]{0,98})/(?P<board_id>\d{1,20})/?(?:\?[^\s]{0,2000})?)"
    r"$",
    re.IGNORECASE,
)

PREFIXED_HOSTS = frozenset({"careers-americas.hyundai.com"})

JAVA_DATE_RE = re.compile(
    r"(?P<month>[A-Z][a-z]{2})\s{1,4}(?P<day>\d{1,2})\s{1,4}"
    r"\d{1,2}:\d{2}:\d{2}\s{1,4}[A-Za-z/_+-]{1,20}\s{1,4}(?P<year>\d{4})"
)

SEARCH_URL = "{origin}{prefix}/search/?q={query}&startrow={startrow}"
GO_URL = "{origin}{prefix}/go/{board}/{board_id}/"
GO_PAGE_URL = "{origin}{prefix}/go/{board}/{board_id}/{startrow}/"
API_URL = "{origin}{prefix}/services/recruiting/v1/jobs"
API_PAGE_MARKER = "reactwidgetloader"

PAGE_SIZE = 10
MAX_PAGES = 40
MAX_DETAIL_FETCHES = 100
DETAIL_FETCH_CONCURRENCY = 8
ENRICHMENT_BUDGET_FRACTION = 0.70

DEFAULT_LOCALE = "en_US"
LOCALE_RE = re.compile(r"[?&](?:amp;)?locale=(?P<locale>[a-z]{2}_[A-Z]{2})\b")

EXTERNAL_ID_RE = re.compile(r"/(?P<id>\d{1,20})/?$")

SUCCESSFACTORS_PAGE_MARKERS = frozenset(
    {"successfactors", "searchresultsshell", "sap.com/careers"}
)


class SuccessFactorsScraper(BaseScraper):
    name = "successfactors"

    def can_handle(self, company: Company) -> bool:
        if company.ats_type == "successfactors":
            return True
        if not company.careers_url:
            return False
        cleaned = company.careers_url.strip()
        if URL_PATTERN.match(cleaned) is not None:
            return True
        prefixed = PREFIXED_URL_PATTERN.match(cleaned)
        return prefixed is not None and prefixed.group("host").lower() in PREFIXED_HOSTS

    async def fetch_jobs(self, company: Company) -> list[RawJob]:
        start = monotonic()
        careers_url = (company.careers_url or "").strip()
        parsed = urlsplit(careers_url)
        if not parsed.netloc:
            raise ScrapeError(f"No successfactors host in {company.careers_url}")
        origin = f"{parsed.scheme}://{parsed.netloc}"
        query = (parse_qs(parsed.query).get("q") or [""])[0]
        match = URL_PATTERN.match(careers_url)
        prefix = ""
        if match is None:
            match = PREFIXED_URL_PATTERN.match(careers_url)
            prefix = match.group("prefix") if match else ""
        board = match.group("board") if match else None
        board_id = match.group("board_id") if match else None
        category_id = int(board_id) if board_id and board_id.isdigit() else 0

        jobs = listing()
        seen_keys: set[str] = set()
        page_size = PAGE_SIZE
        deadline = start + company_budget(self.settings, company) * ENRICHMENT_BUDGET_FRACTION
        for page_index in range(MAX_PAGES):
            startrow = page_index * page_size
            if board and board_id:
                url = (
                    GO_URL.format(
                        origin=origin, prefix=prefix, board=board, board_id=board_id
                    )
                    if page_index == 0
                    else GO_PAGE_URL.format(
                        origin=origin,
                        prefix=prefix,
                        board=board,
                        board_id=board_id,
                        startrow=startrow,
                    )
                )
            else:
                url = SEARCH_URL.format(
                    origin=origin, prefix=prefix, query=quote(query), startrow=startrow
                )
            if page_index > 0:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    logger.info(
                        "successfactors: pagination budget exhausted for %s at page %d",
                        origin,
                        page_index,
                    )
                    mark_partial("successfactors: pagination budget exhausted")
                    break
                try:
                    html_text = await asyncio.wait_for(
                        asyncio.to_thread(fetch_html, url, self.settings),
                        timeout=remaining,
                    )
                except asyncio.TimeoutError:
                    logger.info(
                        "successfactors: pagination timed out at deadline for %s at page %d",
                        origin,
                        page_index,
                    )
                    mark_partial("successfactors: pagination budget exhausted")
                    break
            else:
                html_text = await asyncio.to_thread(fetch_html, url, self.settings)
            page_jobs = parse_listing_page(html_text, origin)
            if not page_jobs:
                if page_index == 0 and API_PAGE_MARKER in html_text.lower():
                    locale = url_locale(company.careers_url or "") or page_locale(html_text)
                    api_jobs = await asyncio.to_thread(
                        self._fetch_api,
                        origin,
                        prefix,
                        query,
                        locale,
                        jobs,
                        category_id,
                        deadline,
                    )
                    if not api_jobs and locale != DEFAULT_LOCALE:
                        api_jobs = await asyncio.to_thread(
                            self._fetch_api,
                            origin,
                            prefix,
                            query,
                            DEFAULT_LOCALE,
                            jobs,
                            category_id,
                            deadline,
                        )
                    break
                if page_index == 0 and not _has_successfactors_marker(html_text):
                    raise ScrapeError(
                        f"{origin} does not look like a SuccessFactors career site"
                    )
                break
            if page_index == 0 and board and board_id and len(page_jobs) > PAGE_SIZE:
                page_size = len(page_jobs)
            added = 0
            for job in page_jobs:
                key = job.external_id or job.url
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                jobs.append(job)
                added += 1
            if added == 0 or len(page_jobs) < page_size:
                break
        else:
            logger.info("successfactors: hit MAX_PAGES=%d cap for %s", MAX_PAGES, origin)
            mark_partial(f"successfactors: hit MAX_PAGES={MAX_PAGES} cap")

        partial_scope = getattr(company, "audio_scope", None) == "partial"
        fetch_list = _select_detail_jobs(jobs, partial_scope, MAX_DETAIL_FETCHES)
        semaphore = asyncio.Semaphore(
            min(self.settings.http_concurrency, DETAIL_FETCH_CONCURRENCY)
        )
        counts = {"enriched": 0, "budget_skipped": 0}
        if fetch_list:
            await asyncio.gather(
                *(
                    self._enrich_job(job, semaphore, deadline, counts)
                    for job in fetch_list
                )
            )
        if counts["budget_skipped"] > 0:
            logger.info(
                "successfactors: enrichment budget exhausted, enriched %d/%d jobs",
                counts["enriched"],
                len(fetch_list),
            )
        return jobs

    def _fetch_api(
        self,
        origin: str,
        prefix: str = "",
        query: str = "",
        locale: str = DEFAULT_LOCALE,
        collected: Optional[list[RawJob]] = None,
        category_id: int = 0,
        deadline: Optional[float] = None,
    ) -> list[RawJob]:
        url = API_URL.format(origin=origin, prefix=prefix)
        jobs: list[RawJob] = []
        seen: set[str] = set()
        for page_number in range(MAX_PAGES):
            if page_number > 0 and deadline is not None and monotonic() >= deadline:
                logger.info(
                    "successfactors: API pagination budget exhausted for %s at page %d",
                    origin,
                    page_number,
                )
                mark_partial("successfactors: pagination budget exhausted")
                break
            body = {
                "locale": locale,
                "pageNumber": page_number,
                "sortBy": "",
                "keywords": query,
                "location": "",
                "facetFilters": {},
                "brand": "",
                "skills": [],
                "categoryId": category_id,
                "alertId": "",
                "rcmCandidateId": "",
            }
            try:
                payload = post_json(url, body, self.settings)
            except FetchError as exc:
                raise ScrapeError(
                    f"successfactors API failed on page {page_number}: {exc}"
                ) from exc
            page_jobs = parse_api_jobs(payload, origin)
            if page_jobs is None:
                if (
                    page_number > 0
                    and isinstance(payload, dict)
                    and isinstance(payload.get("totalJobs"), int)
                ):
                    break
                raise ScrapeError(
                    f"Unexpected successfactors API payload from {url} on page {page_number}"
                )
            new_jobs = [j for j in page_jobs if (j.external_id or j.url) not in seen]
            seen.update(j.external_id or j.url for j in new_jobs)
            jobs.extend(new_jobs)
            if collected is not None:
                collected.extend(new_jobs)
            total = payload.get("totalJobs") if isinstance(payload, dict) else None
            if not new_jobs or not isinstance(total, int) or len(jobs) >= total:
                break
        else:
            logger.info("successfactors: API hit MAX_PAGES=%d cap for %s", MAX_PAGES, origin)
            mark_partial(f"successfactors: hit MAX_PAGES={MAX_PAGES} cap")
        return jobs

    async def _enrich_job(
        self,
        job: RawJob,
        semaphore: asyncio.Semaphore,
        deadline: float,
        counts: dict[str, int],
    ) -> None:
        async with semaphore:
            remaining = deadline - monotonic()
            if remaining <= 0:
                counts["budget_skipped"] += 1
                return
            try:
                detail_html = await asyncio.wait_for(
                    asyncio.to_thread(fetch_html, job.url, self.settings),
                    timeout=remaining,
                )
                detail = extract_detail(detail_html)
            except asyncio.TimeoutError:
                counts["budget_skipped"] += 1
                return
            except Exception as exc:
                logger.warning(
                    "successfactors: detail fetch failed for %s: %s", job.url, exc
                )
                return
        apply_structured_detail(job, detail_html)
        apply_detail(job, detail)
        if not job.description:
            fallback = extract_description(detail_html)
            if fallback:
                job.description = fallback
        counts["enriched"] += 1


def _select_detail_jobs(
    jobs: list[RawJob], partial_scope: bool, limit: int = MAX_DETAIL_FETCHES
) -> list[RawJob]:
    audio = [job for job in jobs if AUDIO_TITLE_RE.search(job.title)]
    if partial_scope:
        return audio[:limit]
    others = [job for job in jobs if not AUDIO_TITLE_RE.search(job.title)]
    return (audio + others)[:limit]


def url_locale(url: str) -> Optional[str]:
    match = LOCALE_RE.search(url)
    return match.group("locale") if match else None


def page_locale(html_text: str) -> str:
    match = LOCALE_RE.search(html_text)
    return match.group("locale") if match else DEFAULT_LOCALE


def _has_successfactors_marker(html_text: str) -> bool:
    lowered = html_text.lower()
    return any(marker in lowered for marker in SUCCESSFACTORS_PAGE_MARKERS)


def parse_listing_page(html_text: str, origin: str) -> list[RawJob]:
    soup = BeautifulSoup(html_text, "html.parser")
    jobs: list[RawJob] = []
    seen: set[str] = set()
    for anchor in soup.find_all("a", href=True):
        class_value: str | list[str] = anchor.get("class") or []
        classes = class_value if isinstance(class_value, list) else [class_value]
        if "jobTitle-link" not in classes:
            continue
        href = str(anchor["href"]).strip()
        if not href:
            continue
        title = anchor.get_text(" ", strip=True)
        if not title:
            continue
        url = urljoin(origin, href)
        external_id = extract_external_id(href)
        key = external_id or url
        if key in seen:
            continue
        seen.add(key)
        row = anchor.find_parent(["tr", "li"])
        jobs.append(
            RawJob(
                title=title,
                url=url,
                external_id=external_id,
                location=_row_location(row) if row is not None else None,
            )
        )
    return jobs


def _row_location(row: Any) -> str | None:
    for node in row.find_all(class_="jobLocation"):
        if node.name == "a" or node.find(class_="jobLocation") is not None:
            continue
        text = node.get_text(" ", strip=True)
        if text:
            return text
    parts: dict[str, str] = {}
    for field in row.find_all(class_="section-field"):
        if field.find_parent(class_="sub-section-desktop") is None and row.find(
            class_="sub-section-desktop"
        ):
            continue
        label_node = field.find(class_="section-label")
        label = label_node.get_text(" ", strip=True).lower() if label_node else ""
        classes = set(field.get("class") or [])
        role = next(
            (
                name
                for name in ("location", "city", "state", "country")
                if name in classes or label == name or label == f"{name}s"
            ),
            None,
        )
        if role is None or role in parts:
            continue
        if label_node is not None:
            label_node.extract()
        value = field.get_text(" ", strip=True)
        if value:
            parts[role] = value
    ordered = [parts.get(name) for name in ("location", "city", "state", "country")]
    names: list[str] = []
    for name in ordered:
        if name and not any(name.lower() == seen.lower() for seen in names):
            names.append(name)
    return ", ".join(names) or None


def parse_api_jobs(payload: Any, origin: str) -> list[RawJob] | None:
    rows = payload.get("jobSearchResult") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    jobs: list[RawJob] = []
    for row in rows:
        response = row.get("response") if isinstance(row, dict) else None
        if not isinstance(response, dict):
            continue
        job_id = str(response.get("id") or "").strip()
        title = str(
            response.get("unifiedStandardTitle") or response.get("title") or ""
        ).strip()
        url_title = str(
            response.get("unifiedUrlTitle") or response.get("urlTitle") or ""
        ).strip()
        if not job_id or not title or not url_title:
            continue
        locales = response.get("supportedLocales")
        locale = str(locales[0]) if isinstance(locales, list) and locales else "en_US"
        encoded_title = quote(unquote(url_title), safe="/-")
        jobs.append(
            RawJob(
                title=title,
                url=f"{origin}/job/{encoded_title}/{job_id}-{locale}/",
                external_id=job_id,
                location=_api_location(response.get("jobLocationShort")),
                posted_date=_api_date(response.get("unifiedStandardStart")),
            )
        )
    return jobs


def _api_location(value: Any) -> str | None:
    values = value if isinstance(value, list) else [value]
    names = [str(v).strip().strip(",").strip() for v in values if v]
    names = [n for n in names if n]
    return "; ".join(names) or None


def _api_date(value: Any) -> date | None:
    if not value:
        return None
    text = str(value).strip()
    parsed = parse_date(text)
    if parsed is not None:
        return parsed
    try:
        return datetime.strptime(text, "%m/%d/%y").date()
    except ValueError:
        return None


def extract_external_id(href: str) -> str | None:
    path = urlsplit(href).path
    match = EXTERNAL_ID_RE.search(path)
    return match.group("id") if match else None


def extract_detail(html_text: str) -> dict[str, Any]:
    soup = BeautifulSoup(html_text, "html.parser")
    detail: dict[str, Any] = {}

    description_nodes = soup.find_all(itemprop="description")
    description_node = max(
        description_nodes, key=lambda node: len(node.get_text(strip=True)), default=None
    )
    if description_node is not None:
        body = description_node.find(class_="jobdescription") or description_node
        content = body.decode_contents().strip()
        if content:
            detail["description"] = content

    posted_node = soup.find(itemprop="datePosted")
    if posted_node is not None:
        posted_value = posted_node.get("content") or posted_node.get_text(
            " ", strip=True
        )
        posted_date = parse_date(posted_value) or _parse_java_date(posted_value)
        if posted_date:
            detail["posted_date"] = posted_date

    emp_node = soup.find(itemprop="employmentType")
    if emp_node is not None:
        emp_value = emp_node.get("content") or emp_node.get_text(" ", strip=True)
        if emp_value and str(emp_value).strip():
            detail["job_type"] = str(emp_value).strip()

    location = microdata_location(html_text)
    if location:
        detail["location"] = location

    return detail


def _parse_java_date(value: Any) -> Optional[date]:
    if not value:
        return None
    match = JAVA_DATE_RE.search(str(value))
    if match is None:
        return None
    try:
        return datetime.strptime(
            f"{match.group('month')} {match.group('day')} {match.group('year')}",
            "%b %d %Y",
        ).date()
    except ValueError:
        return None


def apply_detail(job: RawJob, detail: dict[str, Any]) -> None:
    description = detail.get("description")
    if description:
        job.description = description
    posted_date = detail.get("posted_date")
    if posted_date:
        job.posted_date = posted_date
    location = detail.get("location")
    if location:
        job.location = location
    job_type = detail.get("job_type")
    if job_type and not job.job_type:
        job.job_type = job_type
