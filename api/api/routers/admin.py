from __future__ import annotations

import logging
import re
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from api.auth import LoginRequest, TokenResponse, create_token, require_admin, verify_credentials
from api.config import (
    COMMUNITY_JOB_TTL_DAYS,
    MAX_COMMUNITY_JOB_DAYS,
    SCRAPER_DIR,
    STALE_AFTER_FAILURES,
)
from api.database import get_db
from api.query import featured_clause, listable_clause, page_envelope, paginate_params
from api.schemas import (
    AdminCompanyCreate,
    AdminCompanySuggestion,
    AdminCompanyUpdate,
    AdminJobAudioUpdate,
    AdminJobFeatureUpdate,
    AdminJobFeedback,
    AdminJobRow,
    AdminSiteFeedback,
    AdminSubmission,
    ApproveRequest,
    ApproveResponse,
    CompanyHealthResponse,
    CompanyHealthRow,
    CompanyHealthSummary,
    FeedbackApproveRequest,
    FeedbackApproveResponse,
    RejectRequest,
    ScrapeLogEntry,
    ScrapeStatus,
    StatsResponse,
)
from api.seed_file import SeedWriteError, forget_company, sync_company
from scraper.company_loader import parse_extra_careers_urls
from scraper.config import load_settings
from scraper.models import (
    Company,
    CompanySuggestion,
    Job,
    JobFeedback,
    JobSubmission,
    ScrapeLog,
    SiteFeedback,
)
from scraper.normalizer import Normalizer
from scraper.overrides import effective_categories, effective_is_audio
from scraper.scrapers.base import RawJob

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["admin"])

_scrape_lock = threading.Lock()
_scrape_process: Optional[subprocess.Popen] = None

LOADER_MANAGED_FIELDS = frozenset(
    {
        "name",
        "category",
        "careers_url",
        "extra_careers_urls",
        "open_application",
        "scrape_blocked",
        "priority",
        "verified",
        "scrape_method",
        "ats_type",
        "ats_slug",
    }
)


def _sync_seed(action, *args) -> None:
    try:
        action(*args)
    except SeedWriteError as exc:
        logger.error("seed sync failed, rolling back: %s", exc)
        raise HTTPException(
            status_code=500,
            detail=f"Company saved nowhere: the seed file could not be written ({exc})",
        ) from exc


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest):
    if not verify_credentials(payload.username, payload.password):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token, expires_at = create_token(payload.username)
    return TokenResponse(access_token=token, expires_at=expires_at)


@router.post("/scrape")
def trigger_scrape(
    limit: Optional[int] = Query(None, ge=1),
    _: str = Depends(require_admin),
):
    global _scrape_process
    with _scrape_lock:
        if _scrape_process is not None and _scrape_process.poll() is None:
            raise HTTPException(status_code=409, detail="Scrape already running")
        cmd = [sys.executable, "-m", "scraper.main", "--once"]
        if limit:
            cmd.extend(["--limit", str(limit)])
        _scrape_process = subprocess.Popen(
            cmd,
            cwd=str(SCRAPER_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return {"started": True, "pid": _scrape_process.pid}


@router.get("/scrape/status", response_model=ScrapeStatus)
def scrape_status(db: Session = Depends(get_db), _: str = Depends(require_admin)):
    with _scrape_lock:
        running = _scrape_process is not None and _scrape_process.poll() is None
    recent = (
        db.execute(select(ScrapeLog).order_by(ScrapeLog.id.desc()).limit(20))
        .scalars()
        .all()
    )
    last = (
        db.execute(
            select(func.max(ScrapeLog.finished_at)).where(ScrapeLog.status == "success")
        )
    ).scalar_one_or_none()
    return ScrapeStatus(
        running=running,
        last_finished_at=last,
        recent=[ScrapeLogEntry.model_validate(entry) for entry in recent],
    )


@router.get("/scrape/log")
def scrape_log(
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    _: str = Depends(require_admin),
):
    safe_page, safe_per = paginate_params(page, per_page)
    stmt = select(ScrapeLog).order_by(ScrapeLog.id.desc())
    total = db.execute(select(func.count(ScrapeLog.id))).scalar_one()
    rows = db.execute(stmt.offset((safe_page - 1) * safe_per).limit(safe_per)).scalars().all()
    return page_envelope(
        [ScrapeLogEntry.model_validate(r) for r in rows],
        int(total),
        safe_page,
        safe_per,
    )


@router.get("/companies")
def admin_list_companies(
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    search: Optional[str] = None,
    verified: Optional[bool] = None,
    sort: str = Query("name", pattern="^(name|jobs|board|verified)$"),
    direction: str = Query("asc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
    _: str = Depends(require_admin),
):
    from api.query import companies_with_counts

    safe_page, safe_per = paginate_params(page, per_page)
    stmt = select(Company)
    if verified is not None:
        stmt = stmt.where(Company.verified.is_(verified))
    if search:
        pattern = f"%{search}%"
        stmt = stmt.where(Company.name.ilike(pattern))
    items, total = companies_with_counts(
        db, stmt, safe_page, safe_per, sort=sort, direction=direction
    )
    return page_envelope(items, total, safe_page, safe_per)


@router.get("/companies/health", response_model=CompanyHealthResponse)
def admin_company_health(
    grade: Optional[str] = Query(
        None, pattern="^(failing|silent|furniture|thin|idle|healthy|unscraped)$"
    ),
    url_shape: Optional[str] = Query(
        None, pattern="^(bad_page|not_careers|careers_shaped|ats_board|missing)$"
    ),
    q: Optional[str] = None,
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    sort: str = Query("grade", pattern="^(grade|board|active|name)$"),
    direction: str = Query("desc", pattern="^(asc|desc)$"),
    db: Session = Depends(get_db),
    _: str = Depends(require_admin),
):
    from api.query import company_health_page

    safe_page = max(1, page)
    safe_per = min(max(1, per_page), 200)
    items, total, summary = company_health_page(
        db,
        grade=grade,
        url_shape=url_shape,
        q=q,
        page=safe_page,
        per_page=safe_per,
        sort=sort,
        direction=direction,
    )
    envelope = page_envelope(
        [CompanyHealthRow(**item) for item in items], total, safe_page, safe_per
    )
    return CompanyHealthResponse(**envelope, summary=CompanyHealthSummary(**summary))


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "company"


@router.post("/companies", status_code=201)
def admin_create_company(
    payload: AdminCompanyCreate,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    existing = db.execute(
        select(Company).where(func.lower(Company.name) == payload.name.strip().lower())
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="Company already exists")

    base_slug = _slugify(payload.name)
    slug = base_slug
    suffix = 2
    while db.execute(select(Company.id).where(Company.slug == slug)).scalar_one_or_none():
        slug = f"{base_slug}-{suffix}"
        suffix += 1

    company = Company(
        name=payload.name.strip(),
        slug=slug,
        category=payload.category,
        careers_url=payload.careers_url,
        extra_careers_urls=parse_extra_careers_urls(
            payload.extra_careers_urls, payload.careers_url
        ),
        website_url=payload.website_url,
        verified=bool(payload.verified),
        source="manual",
        scrape_method=payload.scrape_method or "http",
        logo_url=payload.logo_url,
        description=payload.description,
        headquarters=payload.headquarters,
        founded=payload.founded,
    )
    db.add(company)
    db.flush()
    _sync_seed(sync_company, company)
    logger.info("admin=%s created company %s", admin, company.slug)
    return {"id": company.id, "slug": company.slug}


@router.put("/companies/{company_id}")
def admin_update_company(
    company_id: int,
    payload: AdminCompanyUpdate,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")

    updates = payload.model_dump(exclude_unset=True, exclude_none=True)
    previous_name = company.name

    if "name" in updates:
        new_name = updates["name"].strip()
        if not new_name:
            raise HTTPException(status_code=422, detail="Company name cannot be empty")
        collision = db.execute(
            select(Company).where(
                func.lower(Company.name) == new_name.lower(), Company.id != company.id
            )
        ).scalar_one_or_none()
        if collision is not None:
            raise HTTPException(status_code=409, detail="Company already exists")
        updates["name"] = new_name

    if "careers_url" in updates:
        updates["careers_url"] = updates["careers_url"].strip() or None

    if "extra_careers_urls" in updates:
        primary = updates.get("careers_url", company.careers_url)
        updates["extra_careers_urls"] = parse_extra_careers_urls(
            updates["extra_careers_urls"], primary
        )

    scope_changed = "audio_scope" in updates and updates["audio_scope"] != company.audio_scope
    for field, value in updates.items():
        setattr(company, field, value)
    if (updates.keys() & LOADER_MANAGED_FIELDS) or scope_changed:
        company.source = "manual"
    if scope_changed:
        rescore_company_jobs(db, company)
    db.flush()
    _sync_seed(sync_company, company, previous_name)
    logger.info("admin=%s updated company %s: %s", admin, company.slug, list(updates.keys()))
    return {"id": company.id, "updated_fields": sorted(updates.keys())}


@router.delete("/companies/{company_id}")
def admin_delete_company(
    company_id: int,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    company = db.get(Company, company_id)
    if company is None:
        raise HTTPException(status_code=404, detail="Company not found")

    jobs_deleted = db.execute(
        select(func.count(Job.id)).where(Job.company_id == company.id)
    ).scalar_one()
    db.execute(delete(Job).where(Job.company_id == company.id))

    scrape_logs_deleted = db.execute(
        select(func.count(ScrapeLog.id)).where(ScrapeLog.company_id == company.id)
    ).scalar_one()
    db.execute(delete(ScrapeLog).where(ScrapeLog.company_id == company.id))

    submissions_detached = db.execute(
        select(func.count(JobSubmission.id)).where(JobSubmission.company_id == company.id)
    ).scalar_one()
    db.execute(
        update(JobSubmission)
        .where(JobSubmission.company_id == company.id)
        .values(company_id=None)
    )

    name = company.name
    slug = company.slug
    db.delete(company)
    db.flush()
    _sync_seed(forget_company, name)
    logger.info("admin=%s deleted company %s", admin, slug)
    return {
        "deleted": {
            "company": name,
            "jobs": int(jobs_deleted),
            "scrape_logs": int(scrape_logs_deleted),
            "submissions_detached": int(submissions_detached),
        }
    }


def rescore_company_jobs(db: Session, company: Company) -> None:
    normalizer_settings = load_settings()
    scorer = Normalizer(normalizer_settings)
    jobs = (
        db.execute(select(Job).where(Job.company_id == company.id, Job.source == "scraper"))
        .scalars()
        .all()
    )
    for job in jobs:
        rescore_job(scorer, company, job)


def rescore_job(scorer: Normalizer, company: Company, job: Job) -> None:
    raw = RawJob(
        title=job.title,
        url=job.url,
        location=job.location,
        description=job.description,
        job_type=job.job_type,
    )
    normalized = scorer.normalize(
        raw,
        audio_scope=company.audio_scope or "native",
        company_category=company.category,
        company_name=company.name,
    )
    job.relevance_score = normalized.relevance_score
    job.is_audio_related = effective_is_audio(job, normalized.is_audio_related)


@router.get("/submissions")
def admin_list_submissions(
    status: str = Query("pending", pattern="^(pending|approved|rejected|all)$"),
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    _: str = Depends(require_admin),
):
    safe_page, safe_per = paginate_params(page, per_page)
    stmt = select(JobSubmission).order_by(JobSubmission.submitted_at.desc())
    if status != "all":
        stmt = stmt.where(JobSubmission.status == status)
    total = db.execute(
        select(func.count()).select_from(stmt.subquery())
    ).scalar_one()
    rows = (
        db.execute(stmt.offset((safe_page - 1) * safe_per).limit(safe_per))
        .scalars()
        .all()
    )
    return page_envelope(
        [AdminSubmission.model_validate(r) for r in rows],
        int(total),
        safe_page,
        safe_per,
    )


def find_live_community_job(db: Session, submission: JobSubmission) -> Optional[Job]:
    url = submission.url.strip().lower()
    stmt = select(Job).where(
        Job.source == "community",
        Job.is_active.is_(True),
        func.lower(Job.url) == url,
    )
    if submission.company_id is not None:
        stmt = stmt.where(Job.company_id == submission.company_id)
    else:
        stmt = stmt.where(Job.company_id.is_(None))
    return db.execute(stmt.order_by(Job.id)).scalars().first()


def refresh_community_job(row: Job, replacement: Job, normalized) -> None:
    row.title = replacement.title
    row.description = replacement.description
    row.location = replacement.location
    row.country = normalized.country
    row.remote = replacement.remote
    row.job_type = replacement.job_type
    row.seniority = replacement.seniority
    row.salary_min = replacement.salary_min
    row.salary_max = replacement.salary_max
    row.salary_currency = replacement.salary_currency
    row.job_categories = effective_categories(row, normalized.job_categories)
    row.relevance_score = normalized.relevance_score
    row.is_audio_related = effective_is_audio(row, normalized.is_audio_related)
    row.expires_date = replacement.expires_date
    row.is_active = True


def resolve_expiry_days(
    override: Optional[int], requested: Optional[int]
) -> tuple[int, str]:
    if override is not None:
        return max(1, min(override, MAX_COMMUNITY_JOB_DAYS)), "moderator"
    if requested is not None:
        return max(1, min(requested, MAX_COMMUNITY_JOB_DAYS)), "submitter"
    return COMMUNITY_JOB_TTL_DAYS, "default"


@router.post("/submissions/{submission_id}/approve", response_model=ApproveResponse)
def approve_submission(
    submission_id: int,
    payload: Optional[ApproveRequest] = None,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    submission = db.get(JobSubmission, submission_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="Submission not found")
    if submission.status != "pending":
        raise HTTPException(
            status_code=409, detail=f"Submission already {submission.status}"
        )

    expires_days, expires_source = resolve_expiry_days(
        payload.expires_days if payload is not None else None,
        submission.requested_days,
    )
    expires_date = date.today() + timedelta(days=expires_days)

    normalizer = Normalizer(load_settings())
    raw = RawJob(
        title=submission.title,
        url=submission.url,
        location=submission.location,
        description=submission.description,
        job_type=submission.job_type,
        remote_hint=submission.remote,
    )

    scope = "native"
    company_category: str | None = None
    if submission.company_id is not None:
        company = db.get(Company, submission.company_id)
        if company is not None:
            if company.audio_scope:
                scope = company.audio_scope
            company_category = company.category
    normalized = normalizer.normalize(
        raw, audio_scope=scope, company_category=company_category
    )

    job = Job(
        company_id=submission.company_id,
        title=submission.title,
        description=submission.description,
        url=submission.url,
        location=normalized.location,
        country=normalized.country,
        remote=submission.remote or normalized.remote,
        job_type=normalized.job_type or submission.job_type,
        seniority=normalized.seniority,
        salary_min=normalized.salary_min,
        salary_max=normalized.salary_max,
        salary_currency=normalized.salary_currency,
        job_categories=normalized.job_categories,
        relevance_score=normalized.relevance_score,
        is_audio_related=normalized.is_audio_related,
        expires_date=expires_date,
        is_active=True,
        external_id=None,
        source="community",
    )

    duplicate = find_live_community_job(db, submission)

    now = datetime.now(timezone.utc)
    submission.status = "approved"
    submission.reviewed_at = now
    submission.reviewed_by = admin
    if duplicate is not None:
        refresh_community_job(duplicate, job, normalized)
        logger.info(
            "admin=%s approved submission %s; refreshed live job %s in place",
            admin,
            submission_id,
            duplicate.id,
        )
    else:
        db.add(job)

    db.flush()
    published = duplicate if duplicate is not None else job
    job_id = published.id
    wants_feature = submission.feature_requested
    if payload is not None and payload.feature is not None:
        wants_feature = payload.feature
    featured: Optional[str] = None
    if wants_feature:
        days, note = feature_request_terms(
            submission.feature_days, submission.feature_note, payload
        )
        feature_job(published, days, note)
        featured = describe_feature(published)
    logger.info(
        "admin=%s approved submission %s as job %s, expires %s (%s, %d days)",
        admin,
        submission_id,
        job_id,
        expires_date,
        expires_source,
        expires_days,
    )
    return ApproveResponse(
        status="approved",
        job_id=job_id,
        expires_date=expires_date,
        expires_days=expires_days,
        expires_source=expires_source,
        featured=featured,
    )


@router.post("/submissions/{submission_id}/reject")
def reject_submission(
    submission_id: int,
    payload: RejectRequest,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    submission = db.get(JobSubmission, submission_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="Submission not found")
    if submission.status != "pending":
        raise HTTPException(
            status_code=409, detail=f"Submission already {submission.status}"
        )
    now = datetime.now(timezone.utc)
    submission.status = "rejected"
    submission.reviewed_at = now
    submission.reviewed_by = admin
    submission.reject_reason = payload.reason or None
    db.flush()
    logger.info("admin=%s rejected submission %s", admin, submission_id)
    return {"status": "rejected"}


@router.get("/company-suggestions")
def admin_list_company_suggestions(
    status: str = Query("pending", pattern="^(pending|approved|rejected|all)$"),
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    _: str = Depends(require_admin),
):
    safe_page, safe_per = paginate_params(page, per_page)
    stmt = (
        select(CompanySuggestion, Company)
        .join(Company, CompanySuggestion.company_id == Company.id)
        .order_by(CompanySuggestion.submitted_at.desc())
    )
    if status != "all":
        stmt = stmt.where(CompanySuggestion.status == status)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.offset((safe_page - 1) * safe_per).limit(safe_per)).all()
    items = []
    for suggestion, company in rows:
        data = {
            column.name: getattr(suggestion, column.name)
            for column in CompanySuggestion.__table__.columns
        }
        data["company_name"] = company.name
        data["company_slug"] = company.slug
        data["current_careers_url"] = company.careers_url
        data["current_website_url"] = company.website_url
        data["current_category"] = company.category
        items.append(AdminCompanySuggestion.model_validate(data))
    return page_envelope(items, int(total), safe_page, safe_per)


@router.post(
    "/company-suggestions/{suggestion_id}/approve",
    response_model=FeedbackApproveResponse,
)
def approve_company_suggestion(
    suggestion_id: int,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    suggestion = db.get(CompanySuggestion, suggestion_id)
    if suggestion is None:
        raise HTTPException(status_code=404, detail="Suggestion not found")
    if suggestion.status != "pending":
        raise HTTPException(
            status_code=409, detail=f"Suggestion already {suggestion.status}"
        )

    company = db.get(Company, suggestion.company_id)
    applied: list[str] = []
    if company is not None:
        if suggestion.careers_url and suggestion.careers_url != company.careers_url:
            company.careers_url = suggestion.careers_url
            company.ats_type = None
            company.ats_slug = None
            applied.append("careers page (job-board binding cleared, re-detected next scrape)")
        if suggestion.website_url and suggestion.website_url != company.website_url:
            company.website_url = suggestion.website_url
            applied.append("website")
        if suggestion.category and suggestion.category != company.category:
            company.category = suggestion.category
            applied.append("category")
        if suggestion.description:
            company.description = suggestion.description
            applied.append("description")
        if suggestion.links:
            existing = list(company.community_links or [])
            known = {link.get("url") for link in existing}
            added = [link for link in suggestion.links if link.get("url") not in known]
            if added:
                company.community_links = existing + added
                applied.append(f"{len(added)} link(s)")
        if suggestion.headquarters:
            company.headquarters = suggestion.headquarters
            applied.append("headquarters")
        if suggestion.founded:
            company.founded = suggestion.founded
            applied.append("founded")
        if company.source != "manual":
            company.source = "manual"
        db.flush()
        _sync_seed(sync_company, company, company.name)

    now = datetime.now(timezone.utc)
    suggestion.status = "approved"
    suggestion.reviewed_at = now
    suggestion.reviewed_by = admin
    db.flush()
    summary = ", ".join(applied) if applied else "no changes"
    logger.info(
        "admin=%s approved company suggestion %s: %s", admin, suggestion_id, summary
    )
    return FeedbackApproveResponse(status="approved", applied=summary)


@router.post("/company-suggestions/{suggestion_id}/reject")
def reject_company_suggestion(
    suggestion_id: int,
    payload: RejectRequest,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    suggestion = db.get(CompanySuggestion, suggestion_id)
    if suggestion is None:
        raise HTTPException(status_code=404, detail="Suggestion not found")
    if suggestion.status != "pending":
        raise HTTPException(
            status_code=409, detail=f"Suggestion already {suggestion.status}"
        )
    now = datetime.now(timezone.utc)
    suggestion.status = "rejected"
    suggestion.reviewed_at = now
    suggestion.reviewed_by = admin
    suggestion.reject_reason = payload.reason or None
    db.flush()
    logger.info("admin=%s rejected company suggestion %s", admin, suggestion_id)
    return {"status": "rejected"}


def _job_search_terms(search: str) -> list[str]:
    text = search.strip()
    url = text.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    terms = {text, url}
    tail = url.rsplit("/", 1)[-1]
    if tail.isdigit() or len(tail) > 8:
        terms.add(tail)
    return [term for term in terms if term]


def _admin_job_row(job: Job, company_name: Optional[str], listable: bool) -> AdminJobRow:
    return AdminJobRow(
        id=job.id,
        title=job.title,
        company_name=company_name,
        url=job.url,
        location=job.location,
        source=job.source,
        is_active=bool(job.is_active),
        is_audio_related=bool(job.is_audio_related),
        relevance_score=job.relevance_score or 0,
        is_audio_related_override=job.is_audio_related_override,
        on_board=bool(job.is_active and job.is_audio_related and listable),
        featured=job.featured,
        featured_until=job.featured_until,
        featured_note=job.featured_note,
    )


FEATURE_DAYS = 30


def feature_job(job: Job, days: Optional[int] = FEATURE_DAYS, note: Optional[str] = None) -> None:
    if not job.featured:
        job.featured_at = datetime.now(timezone.utc)
    job.featured_until = None if days is None else date.today() + timedelta(days=days)
    job.featured_note = (note or "").strip() or None


def describe_feature(job: Job) -> str:
    if job.featured_until is None:
        return "featured indefinitely"
    return f"featured until {job.featured_until}"


def unfeature_job(job: Job) -> None:
    job.featured_at = None
    job.featured_until = None
    job.featured_note = None


@router.get("/jobs")
def admin_list_jobs(
    search: Optional[str] = None,
    show: str = Query("all", pattern="^(all|hidden|overridden|featured)$"),
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    _: str = Depends(require_admin),
):
    safe_page, safe_per = paginate_params(page, per_page)
    stmt = (
        select(Job, Company.name, listable_clause().label("listable"))
        .outerjoin(Company, Job.company_id == Company.id)
        .order_by(Job.is_active.desc(), Job.relevance_score.desc(), Job.id.desc())
    )
    if show == "hidden":
        stmt = stmt.where(Job.is_active.is_(True), Job.is_audio_related.is_(False))
    elif show == "overridden":
        stmt = stmt.where(Job.is_audio_related_override.is_not(None))
    elif show == "featured":
        stmt = stmt.where(featured_clause())
    if search:
        clauses = []
        for term in _job_search_terms(search):
            pattern = f"%{term}%"
            clauses += [
                Job.title.ilike(pattern),
                Company.name.ilike(pattern),
                Job.url.ilike(pattern),
                Job.external_id == term,
            ]
        stmt = stmt.where(or_(*clauses))
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    rows = db.execute(stmt.offset((safe_page - 1) * safe_per).limit(safe_per)).all()
    items = [_admin_job_row(job, name, bool(listable)) for job, name, listable in rows]
    return page_envelope(items, int(total), safe_page, safe_per)


@router.put("/jobs/{job_id}/audio", response_model=AdminJobRow)
def admin_set_job_audio(
    job_id: int,
    payload: AdminJobAudioUpdate,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    job.is_audio_related_override = payload.is_audio_related
    if payload.is_audio_related is not None:
        job.is_audio_related = payload.is_audio_related
    elif job.company is not None and job.source == "scraper":
        rescore_job(Normalizer(load_settings()), job.company, job)
    db.flush()
    listable = db.execute(
        select(listable_clause()).select_from(Job).where(Job.id == job.id)
    ).scalar_one()
    logger.info(
        "admin=%s set job %s audio override to %s", admin, job_id, payload.is_audio_related
    )
    return _admin_job_row(job, job.company.name if job.company else None, bool(listable))


@router.put("/jobs/{job_id}/featured", response_model=AdminJobRow)
def admin_set_job_featured(
    job_id: int,
    payload: AdminJobFeatureUpdate,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if payload.featured:
        feature_job(job, None if payload.indefinite else payload.days, payload.note)
    else:
        unfeature_job(job)
    db.flush()
    listable = db.execute(
        select(listable_clause()).select_from(Job).where(Job.id == job.id)
    ).scalar_one()
    logger.info("admin=%s set job %s featured=%s", admin, job_id, payload.featured)
    return _admin_job_row(job, job.company.name if job.company else None, bool(listable))


def feature_request_terms(
    requested_days: Optional[int],
    requested_note: Optional[str],
    payload: Optional[FeedbackApproveRequest | ApproveRequest],
) -> tuple[Optional[int], Optional[str]]:
    chosen = payload.model_fields_set if payload is not None else set()
    if payload is not None and chosen & {"feature_days", "feature_indefinite"}:
        days = None if payload.feature_indefinite else payload.feature_days or FEATURE_DAYS
    else:
        days = requested_days
    if payload is not None and "feature_note" in chosen:
        note = payload.feature_note
    else:
        note = requested_note
    return days, note


@router.get("/job-feedback")
def admin_list_job_feedback(
    status: str = Query("pending", pattern="^(pending|approved|rejected|all)$"),
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    _: str = Depends(require_admin),
):
    safe_page, safe_per = paginate_params(page, per_page)
    stmt = (
        select(JobFeedback, Job.title, Company.name)
        .join(Job, JobFeedback.job_id == Job.id)
        .outerjoin(Company, Job.company_id == Company.id)
        .order_by(JobFeedback.submitted_at.desc())
    )
    if status != "all":
        stmt = stmt.where(JobFeedback.status == status)
    total = db.execute(
        select(func.count()).select_from(stmt.subquery())
    ).scalar_one()
    rows = db.execute(stmt.offset((safe_page - 1) * safe_per).limit(safe_per)).all()
    items = []
    for feedback, job_title, company_name in rows:
        data = {
            column.name: getattr(feedback, column.name)
            for column in JobFeedback.__table__.columns
        }
        data["job_title"] = job_title
        data["company_name"] = company_name
        items.append(AdminJobFeedback.model_validate(data))
    return page_envelope(items, int(total), safe_page, safe_per)


@router.post("/job-feedback/{feedback_id}/approve", response_model=FeedbackApproveResponse)
def approve_job_feedback(
    feedback_id: int,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
    payload: Annotated[Optional[FeedbackApproveRequest], Body()] = None,
):
    feedback = db.get(JobFeedback, feedback_id)
    if feedback is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    if feedback.status != "pending":
        raise HTTPException(status_code=409, detail=f"Feedback already {feedback.status}")

    job = db.get(Job, feedback.job_id)
    applied = "no changes"
    if feedback.kind == "not_audio":
        if job is not None:
            job.is_audio_related_override = False
            job.is_audio_related = False
        applied = "marked not audio-related"
    elif feedback.kind == "wrong_category":
        if job is not None and feedback.suggested_categories:
            job.categories_override = feedback.suggested_categories
            job.job_categories = feedback.suggested_categories
            applied = f"categories set to {', '.join(feedback.suggested_categories)}"
        else:
            applied = "no categories suggested"
    elif feedback.kind == "no_longer_available":
        if job is not None:
            job.is_active_override = False
            job.is_active = False
        applied = "taken off the board"
    elif feedback.kind == "feature_request":
        if job is not None:
            days, note = feature_request_terms(
                feedback.feature_days, feedback.feature_note, payload
            )
            feature_job(job, days, note)
            applied = describe_feature(job)
    elif feedback.kind in ("broken_description", "broken_link"):
        applied = "marked handled, no job changes"

    now = datetime.now(timezone.utc)
    feedback.status = "approved"
    feedback.reviewed_at = now
    feedback.reviewed_by = admin
    db.flush()
    logger.info("admin=%s approved job feedback %s: %s", admin, feedback_id, applied)
    return FeedbackApproveResponse(status="approved", applied=applied)


@router.post("/job-feedback/{feedback_id}/reject")
def reject_job_feedback(
    feedback_id: int,
    payload: RejectRequest,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    feedback = db.get(JobFeedback, feedback_id)
    if feedback is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    if feedback.status != "pending":
        raise HTTPException(status_code=409, detail=f"Feedback already {feedback.status}")
    now = datetime.now(timezone.utc)
    feedback.status = "rejected"
    feedback.reviewed_at = now
    feedback.reviewed_by = admin
    feedback.reject_reason = payload.reason or None
    db.flush()
    logger.info("admin=%s rejected job feedback %s", admin, feedback_id)
    return {"status": "rejected"}


@router.get("/site-feedback")
def admin_list_site_feedback(
    status: str = Query("pending", pattern="^(pending|approved|rejected|all)$"),
    page: int = Query(1, ge=1),
    per_page: int = Query(25, ge=1, le=100),
    db: Session = Depends(get_db),
    _: str = Depends(require_admin),
):
    safe_page, safe_per = paginate_params(page, per_page)
    stmt = select(SiteFeedback).order_by(SiteFeedback.submitted_at.desc())
    if status != "all":
        stmt = stmt.where(SiteFeedback.status == status)
    total = db.execute(
        select(func.count()).select_from(stmt.subquery())
    ).scalar_one()
    rows = (
        db.execute(stmt.offset((safe_page - 1) * safe_per).limit(safe_per))
        .scalars()
        .all()
    )
    return page_envelope(
        [AdminSiteFeedback.model_validate(r) for r in rows],
        int(total),
        safe_page,
        safe_per,
    )


@router.post("/site-feedback/{feedback_id}/resolve")
def resolve_site_feedback(
    feedback_id: int,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    feedback = db.get(SiteFeedback, feedback_id)
    if feedback is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    if feedback.status != "pending":
        raise HTTPException(status_code=409, detail=f"Feedback already {feedback.status}")
    now = datetime.now(timezone.utc)
    feedback.status = "approved"
    feedback.reviewed_at = now
    feedback.reviewed_by = admin
    db.flush()
    logger.info("admin=%s resolved site feedback %s", admin, feedback_id)
    return {"status": "approved"}


@router.post("/site-feedback/{feedback_id}/reject")
def reject_site_feedback(
    feedback_id: int,
    payload: RejectRequest,
    db: Session = Depends(get_db),
    admin: str = Depends(require_admin),
):
    feedback = db.get(SiteFeedback, feedback_id)
    if feedback is None:
        raise HTTPException(status_code=404, detail="Feedback not found")
    if feedback.status != "pending":
        raise HTTPException(status_code=409, detail=f"Feedback already {feedback.status}")
    now = datetime.now(timezone.utc)
    feedback.status = "rejected"
    feedback.reviewed_at = now
    feedback.reviewed_by = admin
    feedback.reject_reason = payload.reason or None
    db.flush()
    logger.info("admin=%s rejected site feedback %s", admin, feedback_id)
    return {"status": "rejected"}


@router.get("/stats", response_model=StatsResponse)
def admin_stats(db: Session = Depends(get_db), _: str = Depends(require_admin)):
    total_jobs = db.execute(
        select(func.count(Job.id)).where(Job.is_active.is_(True))
    ).scalar_one()
    related_jobs = db.execute(
        select(func.count(Job.id)).where(
            Job.is_active.is_(True), Job.is_audio_related.is_(True)
        )
    ).scalar_one()
    total_companies = db.execute(select(func.count(Company.id))).scalar_one()
    verified = db.execute(
        select(func.count(Company.id)).where(Company.verified.is_(True))
    ).scalar_one()
    companies_with_board_jobs = db.execute(
        select(func.count(func.distinct(Job.company_id)))
        .join(Company, Job.company_id == Company.id)
        .where(
            Job.is_active.is_(True),
            Job.is_audio_related.is_(True),
            or_(
                Job.source == "community",
                Job.is_active_override.is_(True),
                Company.consecutive_failures < STALE_AFTER_FAILURES,
            ),
        )
    ).scalar_one()
    pending = db.execute(
        select(func.count(JobSubmission.id)).where(JobSubmission.status == "pending")
    ).scalar_one()
    remote = db.execute(
        select(func.count(Job.id)).where(Job.remote.is_(True), Job.is_active.is_(True))
    ).scalar_one()

    by_seniority_rows = db.execute(
        select(Job.seniority, func.count(Job.id))
        .where(Job.is_active.is_(True))
        .group_by(Job.seniority)
    ).all()
    by_seniority = {
        (row[0] or "unknown"): int(row[1]) for row in by_seniority_rows
    }

    counts: dict[str, int] = {}
    cat_rows = db.execute(
        select(Job.job_categories).where(Job.is_active.is_(True))
    ).all()
    for (cats,) in cat_rows:
        for cat in cats or []:
            counts[cat] = counts.get(cat, 0) + 1

    last_scrape = db.execute(
        select(func.max(ScrapeLog.started_at))
    ).scalar_one_or_none()

    return StatsResponse(
        total_active_jobs=int(total_jobs),
        audio_related_jobs=int(related_jobs),
        total_companies=int(total_companies),
        verified_companies=int(verified),
        companies_with_board_jobs=int(companies_with_board_jobs),
        pending_submissions=int(pending),
        jobs_by_seniority=by_seniority,
        jobs_by_category=counts,
        remote_jobs=int(remote),
        last_scrape_at=last_scrape,
    )
