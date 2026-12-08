from __future__ import annotations

import argparse

from sqlalchemy import select

from scraper.countries import detect_country
from scraper.database import dispose_engine, init_db, session_scope
from scraper.models import Company, Job
from scraper.normalizer import (
    category_to_scope,
    classify_categories,
    detect_seniority,
    infer_job_type,
    score_relevance,
    with_company_domain,
)
from scraper.overrides import effective_categories, effective_is_audio
from scraper.text_location import location_from_text


def backfill(dry_run: bool = False) -> None:
    with session_scope() as session:
        companies = session.execute(select(Company)).scalars().all()
        scoped = 0
        for company in companies:
            if company.source == "manual":
                continue
            desired = category_to_scope(company.category)
            if company.audio_scope != desired:
                company.audio_scope = desired
                scoped += 1
        print(f"company scopes synced: {scoped} updated, {len(companies) - scoped} unchanged")

        rows = session.execute(
            select(Job, Company.audio_scope, Company.category, Company.name)
            .join(Company, Job.company_id == Company.id)
            .where(Job.source == "scraper")
        ).all()

        related = 0
        relevance_updated = 0
        recategorized = 0
        seniority_updated = 0
        job_type_updated = 0
        relocated = 0
        located = 0
        for job, scope, company_category, company_name in rows:
            if not job.location:
                guessed = location_from_text(job.description)
                if guessed:
                    job.location = guessed
                    located += 1
            country = detect_country(job.location)
            if job.country != country:
                job.country = country
                relocated += 1
            keyword_categories = classify_categories(
                job.title, job.description, company_category
            )
            score, computed_related = score_relevance(
                job.title,
                job.description,
                effective_categories(job, keyword_categories),
                scope or "native",
                company_name,
            )
            categories = effective_categories(
                job, with_company_domain(keyword_categories, company_category)
            )
            is_related = effective_is_audio(job, computed_related)
            if list(job.job_categories or []) != categories:
                job.job_categories = categories
                recategorized += 1
            if job.relevance_score != score or job.is_audio_related != is_related:
                relevance_updated += 1
            job.relevance_score = score
            job.is_audio_related = is_related
            related += is_related

            seniority = detect_seniority(job.title)
            if job.seniority != seniority:
                job.seniority = seniority
                seniority_updated += 1

            job_type = infer_job_type(job.title, job.description, job.job_type)
            if job.job_type != job_type:
                job.job_type = job_type
                job_type_updated += 1

        print(
            f"scored {len(rows)} scraped jobs: {related} audio-related, "
            f"{len(rows) - related} filtered out, {relevance_updated} relevance changed, "
            f"{recategorized} recategorized, {seniority_updated} seniority changed, "
            f"{job_type_updated} job_type changed, {relocated} country changed, "
            f"{located} located from description text"
        )

        if dry_run:
            session.rollback()
            print("dry run: no changes written")


def main() -> None:
    parser = argparse.ArgumentParser(description="Score existing jobs for audio relevance")
    parser.add_argument("--dry-run", action="store_true", help="Report counts without writing")
    args = parser.parse_args()
    init_db()
    try:
        backfill(dry_run=args.dry_run)
    finally:
        dispose_engine()


if __name__ == "__main__":
    main()
