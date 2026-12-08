from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Optional
from urllib.parse import urlsplit

from sqlalchemy import select, update

from scraper.company_loader import careers_urls_for
from scraper.config import Settings
from scraper.database import get_session_factory
from scraper.deduplicator import merge_identity, seed_query_keys
from scraper.models import Company
from scraper.scrapers.ats.adp import AdpScraper
from scraper.scrapers.ats.alignerr import AlignerrScraper
from scraper.scrapers.ats.amazon import AmazonScraper
from scraper.scrapers.ats.apple import AppleScraper
from scraper.scrapers.ats.ashby import AshbyScraper
from scraper.scrapers.ats.awsm import AwsmScraper
from scraper.scrapers.ats.bamboohr import BambooHRScraper
from scraper.scrapers.ats.dayforce import DayforceScraper
from scraper.scrapers.ats.dover import DoverScraper
from scraper.scrapers.ats.eightfold import EightfoldScraper
from scraper.scrapers.ats.gibson import GibsonScraper
from scraper.scrapers.ats.greenhouse import GreenhouseScraper
from scraper.scrapers.ats.haileyhr import HaileyHrScraper
from scraper.scrapers.ats.homerun import HomerunScraper
from scraper.scrapers.ats.icims import IcimsScraper
from scraper.scrapers.ats.jibe import JibeScraper
from scraper.scrapers.ats.jobsyn import JobsynScraper
from scraper.scrapers.ats.jobvite import JobviteScraper
from scraper.scrapers.ats.jtable import JTableScraper
from scraper.scrapers.ats.lever import LeverScraper
from scraper.scrapers.ats.open_positions import OpenPositionsScraper
from scraper.scrapers.ats.oracle import OracleScraper
from scraper.scrapers.ats.paylocity import PaylocityScraper
from scraper.scrapers.ats.personio import PersonioScraper
from scraper.scrapers.ats.pinpoint import PinpointScraper
from scraper.scrapers.ats.recruitee import RecruiteeScraper
from scraper.scrapers.ats.results_list import ResultsListScraper
from scraper.scrapers.ats.rippling import RipplingScraper
from scraper.scrapers.ats.sigma import SigmaScraper
from scraper.scrapers.ats.smartrecruiters import SmartRecruitersScraper
from scraper.scrapers.ats.successfactors import SuccessFactorsScraper
from scraper.scrapers.ats.taleo import TaleoScraper
from scraper.scrapers.ats.teamtailor import TeamtailorScraper
from scraper.scrapers.ats.ultipro import UltiproScraper
from scraper.scrapers.ats.workable import WorkableScraper
from scraper.scrapers.ats.workday import WorkdayScraper
from scraper.scrapers.ats.wp_category import WpCategoryScraper
from scraper.scrapers.ats_discovery import discover
from scraper.scrapers.base import (
    RawJob,
    ScrapeResult,
    company_budget,
    salvage,
    salvaged_result,
    track_listing,
)
from scraper.scrapers.http_scraper import HttpScraper
from scraper.scrapers.playwright_scraper import PlaywrightScraper

logger = logging.getLogger(__name__)

MULTI_URL_BUDGET_UNITS = 3.0
DISCOVERY_VERIFY_LABEL = "verify"



SEARCH_PATH_RE = re.compile(r"/search-?jobs/[^/?#]{1,120}", re.IGNORECASE)


def is_search_scoped(url: str) -> bool:
    parts = urlsplit(url)
    return bool(parts.query) or SEARCH_PATH_RE.search(parts.path) is not None

class ScrapePipeline:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.http_semaphore = asyncio.Semaphore(settings.http_concurrency)
        self.playwright_semaphore = asyncio.Semaphore(settings.playwright_concurrency)
        self.attempts: list[tuple[str, str]] = []
        self.greenhouse = GreenhouseScraper(settings)
        self.lever = LeverScraper(settings)
        self.workable = WorkableScraper(settings)
        self.ashby = AshbyScraper(settings)
        self.smartrecruiters = SmartRecruitersScraper(settings)
        self.recruitee = RecruiteeScraper(settings)
        self.bamboohr = BambooHRScraper(settings)
        self.workday = WorkdayScraper(settings)
        self.apple = AppleScraper(settings)
        self.eightfold = EightfoldScraper(settings)
        self.pinpoint = PinpointScraper(settings)
        self.paylocity = PaylocityScraper(settings)
        self.oracle = OracleScraper(settings)
        self.taleo = TaleoScraper(settings)
        self.teamtailor = TeamtailorScraper(settings)
        self.homerun = HomerunScraper(settings)
        self.results_list = ResultsListScraper(settings)
        self.personio = PersonioScraper(settings)
        self.jtable = JTableScraper(settings)
        self.rippling = RipplingScraper(settings)
        self.dayforce = DayforceScraper(settings)
        self.open_positions = OpenPositionsScraper(settings)
        self.alignerr = AlignerrScraper(settings)
        self.haileyhr = HaileyHrScraper(settings)
        self.icims = IcimsScraper(settings)
        self.adp = AdpScraper(settings)
        self.ultipro = UltiproScraper(settings)
        self.dover = DoverScraper(settings)
        self.jobvite = JobviteScraper(settings)
        self.successfactors = SuccessFactorsScraper(settings)
        self.amazon = AmazonScraper(settings)
        self.sigma = SigmaScraper(settings)
        self.gibson = GibsonScraper(settings)
        self.jibe = JibeScraper(settings)
        self.jobsyn = JobsynScraper(settings)
        self.awsm = AwsmScraper(settings)
        self.wp_category = WpCategoryScraper(settings)
        self.http = HttpScraper(settings)
        self.playwright: PlaywrightScraper | None = None
        self.stealth: PlaywrightScraper | None = None
        self._ats_map: dict[str, object] = {
            "greenhouse": self.greenhouse,
            "lever": self.lever,
            "workable": self.workable,
            "ashby": self.ashby,
            "smartrecruiters": self.smartrecruiters,
            "recruitee": self.recruitee,
            "bamboohr": self.bamboohr,
            "workday": self.workday,
            "apple": self.apple,
            "eightfold": self.eightfold,
            "pinpoint": self.pinpoint,
            "paylocity": self.paylocity,
            "oracle": self.oracle,
            "taleo": self.taleo,
            "teamtailor": self.teamtailor,
            "homerun": self.homerun,
            "results_list": self.results_list,
            "personio": self.personio,
            "jtable": self.jtable,
            "rippling": self.rippling,
            "dayforce": self.dayforce,
            "open_positions": self.open_positions,
            "alignerr": self.alignerr,
            "haileyhr": self.haileyhr,
            "icims": self.icims,
            "adp": self.adp,
            "ultipro": self.ultipro,
            "dover": self.dover,
            "jobvite": self.jobvite,
            "successfactors": self.successfactors,
            "amazon": self.amazon,
            "sigma": self.sigma,
            "gibson": self.gibson,
            "jibe": self.jibe,
            "jobsyn": self.jobsyn,
            "awsm": self.awsm,
            "wp_category": self.wp_category,
        }

    def _playwright_scraper(self) -> PlaywrightScraper:
        if self.playwright is None:
            self.playwright = PlaywrightScraper(self.settings)
        return self.playwright

    def _stealth_scraper(self) -> PlaywrightScraper:
        if self.stealth is None:
            self.stealth = PlaywrightScraper(self.settings, stealth=True)
        return self.stealth

    async def _attempt(
        self,
        scraper,
        company: Company,
        semaphore: asyncio.Semaphore,
        label: str,
    ) -> ScrapeResult:
        budget = company_budget(self.settings, company)
        async with semaphore:
            with track_listing() as registry:
                try:
                    result = await asyncio.wait_for(scraper.scrape(company), timeout=budget)
                except asyncio.TimeoutError:
                    error = f"timeout after {budget:.0f}s"
                    kept = salvage(registry)
                    if kept:
                        result = salvaged_result(
                            company.id, label, kept, error, timed_out=True
                        )
                    else:
                        result = ScrapeResult(
                            company_id=company.id,
                            method=label,
                            error=error,
                            timed_out=True,
                        )
                except Exception as exc:
                    result = ScrapeResult(
                        company_id=company.id,
                        method=label,
                        error=f"{type(exc).__name__}: {exc}",
                    )
        if result.salvaged:
            logger.info(
                "%s: %s %s; deactivation suppressed",
                company.name,
                label,
                result.error,
            )
        self.attempts.append((label, "ok" if result.success else f"fail ({result.error})"))
        return result

    def _persist_ats_discovery(
        self, company_id: int, ats_type: str, ats_slug: str, overwrite: bool = False
    ) -> None:
        try:
            factory = get_session_factory()
            with factory() as session:
                statement = update(Company).where(Company.id == company_id)
                if not overwrite:
                    statement = statement.where(Company.ats_type.is_(None))
                session.execute(
                    statement.values(ats_type=ats_type, ats_slug=ats_slug)
                )
                session.commit()
            logger.info(
                "discovered ATS %s slug=%s for company_id=%s",
                ats_type,
                ats_slug,
                company_id,
            )
        except Exception as exc:
            logger.warning("failed to persist ATS discovery: %s", exc)

    async def scrape_company(self, company: Company) -> ScrapeResult:
        if not company.careers_url:
            return ScrapeResult(
                company_id=company.id, method="none", error="no careers_url"
            )
        urls = careers_urls_for(company)
        if len(urls) <= 1:
            return await self._scrape_one(company)
        return await self._scrape_every(company, urls)

    def _slug_for_url(self, company: Company, url: str) -> Optional[str]:
        scraper = self._ats_map.get(company.ats_type or "")
        extract = getattr(scraper, "extract_slug", None)
        if not company.ats_slug or extract is None:
            return company.ats_slug
        derived = extract(url)
        return derived or company.ats_slug

    def _company_for_url(self, company: Company, url: str) -> Company:
        if (company.careers_url or "").strip() == url:
            return company
        return Company(
            id=company.id,
            name=company.name,
            slug=company.slug,
            category=company.category,
            careers_url=url,
            website_url=company.website_url,
            verified=company.verified,
            source=company.source,
            scrape_method=company.scrape_method,
            audio_scope=company.audio_scope,
            ats_type=company.ats_type,
            ats_slug=self._slug_for_url(company, url),
            priority=bool(company.priority),
        )

    async def _scrape_every(
        self, company: Company, urls: list[str]
    ) -> ScrapeResult:
        seed_keys = seed_query_keys(urls)
        budget = company_budget(self.settings, company) * MULTI_URL_BUDGET_UNITS
        deadline = time.monotonic() + budget
        merged: dict[str, RawJob] = {}
        methods: list[str] = []
        errors: list[str] = []
        succeeded = 0
        all_trusted = True
        complete = 0
        salvaged = False

        for index, url in enumerate(urls):
            if index and time.monotonic() >= deadline:
                errors.append(f"{url}: skipped, {budget:.0f}s budget exhausted")
                continue
            result = await self._scrape_one(self._company_for_url(company, url))
            if not result.success:
                errors.append(f"{url}: {result.error}")
                continue
            succeeded += 1
            methods.append(result.method)
            salvaged = salvaged or result.salvaged
            if result.partial:
                if result.error:
                    errors.append(f"{url}: {result.error}")
            else:
                complete += 1
            if not result.trust_empty:
                all_trusted = False
            for raw in result.jobs:
                merged.setdefault(merge_identity(raw, seed_keys), raw)

        partial = complete < len(urls)
        if partial:
            logger.info(
                "%s scraped %d of %d careers URLs in full, deactivation suppressed",
                company.name,
                complete,
                len(urls),
            )
        return ScrapeResult(
            company_id=company.id,
            success=succeeded > 0,
            method="+".join(dict.fromkeys(methods)) or "none",
            jobs=list(merged.values()),
            error="; ".join(errors)[:500] or None,
            trust_empty=all_trusted and not partial,
            partial=partial,
            salvaged=salvaged,
        )

    async def _scrape_one(self, company: Company) -> ScrapeResult:

        stored_ats_failed = False
        ats_claim_failed = False
        ats_failures: list[tuple[str, str]] = []
        if company.ats_type and company.ats_type in self._ats_map:
            scraper = self._ats_map[company.ats_type]
            result = await self._attempt(
                scraper, company, self.http_semaphore, company.ats_type
            )
            if result.success:
                result.trust_empty = not result.partial
                return result
            if result.rate_limited:
                return self._rate_limited_result(company, company.ats_type, result)
            if result.timed_out:
                return self._timed_out_result(company, company.ats_type, result)
            stored_ats_failed = True
            ats_failures.append((company.ats_type, result.error or "unknown error"))

        ats_scrapers = (
            self.greenhouse,
            self.lever,
            self.workable,
            self.ashby,
            self.smartrecruiters,
            self.recruitee,
            self.bamboohr,
            self.workday,
            self.pinpoint,
            self.paylocity,
            self.oracle,
            self.taleo,
            self.teamtailor,
            self.homerun,
            self.results_list,
            self.personio,
            self.jtable,
            self.rippling,
            self.dayforce,
            self.open_positions,
            self.alignerr,
            self.haileyhr,
            self.icims,
            self.adp,
            self.ultipro,
            self.amazon,
            self.apple,
            self.eightfold,
            self.dover,
            self.jobvite,
            self.successfactors,
            self.sigma,
            self.gibson,
            self.jibe,
            self.jobsyn,
            self.awsm,
            self.wp_category,
        )
        for ats in ats_scrapers:
            if ats.name == company.ats_type:
                continue
            if ats.can_handle(company):
                result = await self._attempt(ats, company, self.http_semaphore, ats.name)
                if result.success:
                    result.trust_empty = not result.partial
                    return result
                if result.rate_limited:
                    return self._rate_limited_result(company, ats.name, result)
                if result.timed_out:
                    return self._timed_out_result(company, ats.name, result)
                # A dedicated scraper recognised this board and could not read it.
                # Whatever the generic fallbacks return next is a first page at
                # best, so it must not be trusted to retire the rest.
                logger.info(
                    "%s: %s claimed this board but failed (%s); "
                    "falling back with deactivation suppressed",
                    company.name,
                    ats.name,
                    result.error,
                )
                ats_claim_failed = True
                ats_failures.append((ats.name, result.error or "unknown error"))
                break

        # A generic fallback after an ATS scraper claimed the board reads only
        # what the careers page renders — typically the first page. Marking it
        # partial keeps reconcile from deactivating everything it did not see.
        fallback_is_partial = stored_ats_failed or ats_claim_failed

        skip_http = company.scrape_method == "playwright"
        if not skip_http:
            result = await self._attempt(self.http, company, self.http_semaphore, "http")
            await self._try_discovery(company, result.html, stored_ats_failed)
            if result.success:
                result.partial = result.partial or fallback_is_partial
                return result

        result = await self._attempt(
            self._playwright_scraper(), company, self.playwright_semaphore, "playwright"
        )
        await self._try_discovery(company, result.html, stored_ats_failed)
        if result.success:
            result.partial = result.partial or fallback_is_partial
            return result

        result = await self._attempt(
            self._stealth_scraper(), company, self.playwright_semaphore, "stealth"
        )
        await self._try_discovery(company, result.html, stored_ats_failed)
        if result.success:
            result.partial = result.partial or fallback_is_partial
            return result

        last_error = result.error or "all methods failed"
        if ats_failures:
            binding_errors = "; ".join(
                f"{label} binding failed: {error}" for label, error in ats_failures
            )
            last_error = f"{binding_errors}; careers page: {last_error}"
        return ScrapeResult(company_id=company.id, method="none", error=last_error)

    def _timed_out_result(
        self, company: Company, label: str, result: ScrapeResult
    ) -> ScrapeResult:
        logger.info(
            "%s: %s timed out, skipping generic fallback and keeping existing rows",
            company.name,
            label,
        )
        return ScrapeResult(
            company_id=company.id,
            method="none",
            error=f"{label} binding failed: {result.error}",
            timed_out=True,
        )

    def _rate_limited_result(
        self, company: Company, label: str, result: ScrapeResult
    ) -> ScrapeResult:
        logger.info("%s: %s rate limited, skipping generic fallback", company.name, label)
        return ScrapeResult(
            company_id=company.id,
            method="none",
            error=f"{label} binding failed: {result.error}",
            rate_limited=True,
        )

    async def _try_discovery(
        self, company: Company, html: str | None, overwrite: bool = False
    ) -> None:
        if not html:
            return
        if is_search_scoped(company.careers_url or ""):
            return
        findings = discover(html, company.careers_url or "")
        if not findings:
            return
        for ats_type, ats_slug in findings[:5]:
            if overwrite and (ats_type, ats_slug) == (company.ats_type, company.ats_slug):
                continue
            if self._board_claimed_elsewhere(company.id, ats_type, ats_slug):
                logger.info(
                    "skipping ATS %s slug=%s for company_id=%s: claimed by another company",
                    ats_type,
                    ats_slug,
                    company.id,
                )
                continue
            if not ats_slug.strip():
                logger.info(
                    "skipping ATS %s for company_id=%s: discovered slug is empty",
                    ats_type,
                    company.id,
                )
                continue
            scraper = self._ats_map.get(ats_type)
            if scraper is None:
                logger.info(
                    "skipping ATS %s slug=%s for company_id=%s: no scraper registered",
                    ats_type,
                    ats_slug,
                    company.id,
                )
                continue
            probe = Company(
                id=company.id,
                name=company.name,
                slug=company.slug,
                category=company.category,
                careers_url=company.careers_url,
                website_url=company.website_url,
                verified=company.verified,
                source=company.source,
                scrape_method=company.scrape_method,
                audio_scope=company.audio_scope,
                ats_type=ats_type,
                ats_slug=ats_slug,
            )
            result = await self._attempt(
                scraper, probe, self.http_semaphore, f"{DISCOVERY_VERIFY_LABEL}:{ats_type}"
            )
            if not result.success or not result.jobs:
                logger.info(
                    "skipping ATS %s slug=%s for company_id=%s: verification failed (%s)",
                    ats_type,
                    ats_slug,
                    company.id,
                    result.error,
                )
                continue
            self._persist_ats_discovery(company.id, ats_type, ats_slug, overwrite)
            return

    def _board_claimed_elsewhere(
        self, company_id: int, ats_type: str, ats_slug: str
    ) -> bool:
        try:
            factory = get_session_factory()
            with factory() as session:
                found = session.execute(
                    select(Company.id)
                    .where(Company.ats_type == ats_type)
                    .where(Company.ats_slug == ats_slug)
                    .where(Company.id != company_id)
                    .limit(1)
                ).first()
            return found is not None
        except Exception as exc:
            logger.warning("failed to check ATS ownership: %s", exc)
            return False

    async def close(self) -> None:
        if self.playwright is not None:
            await self.playwright.close()
        if self.stealth is not None:
            await self.stealth.close()
