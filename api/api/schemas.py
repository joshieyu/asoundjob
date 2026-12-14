from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from api.config import MAX_COMMUNITY_JOB_DAYS

FAILING_AFTER_FAILURES = 2
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class CompanyBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    logo_url: Optional[str] = None
    website_url: Optional[str] = None
    headquarters: Optional[str] = None


class JobSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    url: str
    location: Optional[str] = None
    country: Optional[str] = None
    country_name: Optional[str] = None
    remote: bool
    job_type: Optional[str] = None
    seniority: Optional[str] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    salary_currency: Optional[str] = None
    job_categories: list[str] = []
    posted_date: Optional[date] = None
    scraped_at: datetime
    created_at: datetime
    expires_date: Optional[date] = None
    is_active: bool
    source: str
    company: Optional[CompanyBrief] = None
    featured: bool = False
    featured_note: Optional[str] = Field(default=None, validation_alias="live_featured_note")


class JobDetail(JobSummary):
    description: Optional[str] = None


class PaginatedJobs(BaseModel):
    items: list[JobSummary]
    total: int
    page: int
    per_page: int
    pages: int


class OpenApplicationCompany(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    category: str
    careers_url: Optional[str] = None
    open_roles: int = 0


class OpenApplicationsResponse(BaseModel):
    companies: list[OpenApplicationCompany]
    total: int


class BlockedCompany(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    category: str
    careers_url: Optional[str] = None


class BlockedCompaniesResponse(BaseModel):
    companies: list[BlockedCompany]
    total: int


class CompanyLink(BaseModel):
    label: str = Field(min_length=1, max_length=80)
    url: str = Field(min_length=8, max_length=1000)

    @field_validator("url")
    @classmethod
    def link_must_be_http(cls, value: str) -> str:
        if not re.match(r"^https?://", value.strip()):
            raise ValueError("link url must start with http:// or https://")
        return value.strip()


class CompanyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    category: str
    careers_url: Optional[str] = None
    website_url: Optional[str] = None
    logo_url: Optional[str] = None
    description: Optional[str] = None
    headquarters: Optional[str] = None
    founded: Optional[int] = None
    verified: bool
    source: str
    created_at: datetime
    community_links: Optional[list[CompanyLink]] = None
    active_jobs_count: int = 0
    board_jobs_count: int = 0
    scrape_blocked: bool = False
    open_application: bool = False
    consecutive_failures: int = 0
    last_scraped_at: Optional[datetime] = None

    @field_validator("last_scraped_at")
    @classmethod
    def last_scraped_at_is_utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    @computed_field  # type: ignore[prop-decorator]
    @property
    def scrape_status(self) -> str:
        if (
            not self.verified
            or self.scrape_blocked
            or not self.careers_url
            or self.last_scraped_at is None
        ):
            return "untracked"
        if self.consecutive_failures >= FAILING_AFTER_FAILURES:
            return "failing"
        return "tracked"


class CompanyCategoryInfo(BaseModel):
    name: str
    company_count: int
    board_jobs_count: int


class CompanyCategoriesResponse(BaseModel):
    categories: list[CompanyCategoryInfo]
    total: int


class CompanySuggestionRequest(BaseModel):
    careers_url: Optional[str] = Field(default=None, max_length=1000)
    website_url: Optional[str] = Field(default=None, max_length=1000)
    category: Optional[str] = Field(default=None, max_length=100)
    description: Optional[str] = Field(default=None, max_length=2000)
    links: Optional[list[CompanyLink]] = Field(default=None, max_length=10)
    headquarters: Optional[str] = Field(default=None, max_length=200)
    founded: Optional[int] = Field(default=None, ge=1800, le=2100)
    comment: Optional[str] = Field(default=None, max_length=2000)
    submitter_email: Optional[str] = Field(default=None, max_length=320)

    @field_validator("submitter_email")
    @classmethod
    def email_must_be_valid(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not EMAIL_RE.match(value):
            raise ValueError("invalid email address")
        return value

    @field_validator("careers_url", "website_url")
    @classmethod
    def urls_must_be_http(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        if not re.match(r"^https?://", value.strip()):
            raise ValueError("url must start with http:// or https://")
        return value.strip()

    @model_validator(mode="after")
    def must_suggest_something(self) -> CompanySuggestionRequest:
        has_description = bool(self.description and self.description.strip())
        has_category = bool(self.category and self.category.strip())
        has_comment = bool(self.comment and self.comment.strip())
        if not (
            self.careers_url
            or self.website_url
            or has_category
            or has_description
            or self.links
            or self.headquarters
            or self.founded
            or has_comment
        ):
            raise ValueError("a suggestion needs at least one change or a comment")
        return self


class AdminCompanySuggestion(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: int
    company_name: Optional[str] = None
    company_slug: Optional[str] = None
    careers_url: Optional[str] = None
    website_url: Optional[str] = None
    category: Optional[str] = None
    current_careers_url: Optional[str] = None
    current_website_url: Optional[str] = None
    current_category: Optional[str] = None
    description: Optional[str] = None
    links: Optional[list[CompanyLink]] = None
    headquarters: Optional[str] = None
    founded: Optional[int] = None
    comment: Optional[str] = None
    submitter_email: Optional[str] = None
    status: str
    submitted_at: datetime
    reviewed_at: Optional[datetime] = None
    reviewed_by: Optional[str] = None
    reject_reason: Optional[str] = None


class PaginatedCompanies(BaseModel):
    items: list[CompanyResponse]
    total: int
    page: int
    per_page: int
    pages: int


class CompanyDetail(CompanyResponse):
    jobs: list[JobSummary] = []


class CategoryInfo(BaseModel):
    id: str
    name: str
    description: str
    job_count: int


class CountryInfo(BaseModel):
    code: str
    name: str
    job_count: int


class CountriesResponse(BaseModel):
    countries: list[CountryInfo]
    unknown_count: int


class CategoriesResponse(BaseModel):
    categories: list[CategoryInfo]


class ResourceSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    slug: str
    summary: Optional[str] = None
    category: str
    sort_order: int
    read_time: Optional[int] = None
    published: bool


class ResourceDetail(ResourceSummary):
    body: str
    created_at: datetime
    updated_at: datetime


class PaginatedResources(BaseModel):
    items: list[ResourceSummary]
    total: int
    page: int
    per_page: int
    pages: int


class JobSubmissionRequest(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    company_name: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=8, max_length=1000)
    description: str = Field(min_length=20, max_length=20000)
    location: Optional[str] = Field(default=None, max_length=200)
    remote: bool = False
    job_type: Optional[str] = Field(default=None, max_length=50)
    salary_range: Optional[str] = Field(default=None, max_length=100)
    experience_level: Optional[str] = Field(default=None, max_length=50)
    audio_domain: Optional[str] = Field(default=None, max_length=50)
    duration_days: Optional[int] = Field(default=None, ge=1, le=MAX_COMMUNITY_JOB_DAYS)
    feature_requested: bool = False
    feature_days: Optional[int] = Field(default=None, ge=1, le=365)
    feature_indefinite: bool = False
    feature_note: Optional[str] = Field(default=None, max_length=1000)
    submitter_name: Optional[str] = Field(default=None, max_length=200)
    submitter_email: Optional[str] = Field(default=None, max_length=320)

    @model_validator(mode="after")
    def feature_fields_only_when_requested(self) -> JobSubmissionRequest:
        if not self.feature_requested:
            self.feature_days = None
            self.feature_indefinite = False
            self.feature_note = None
        elif self.feature_indefinite:
            self.feature_days = None
        elif self.feature_days is None:
            self.feature_days = 30
        return self

    @field_validator("submitter_email")
    @classmethod
    def email_must_be_valid(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not EMAIL_RE.match(value):
            raise ValueError("invalid email address")
        return value

    @field_validator("url")
    @classmethod
    def url_must_be_http(cls, value: str) -> str:
        if not re.match(r"^https?://", value.strip()):
            raise ValueError("url must start with http:// or https://")
        return value.strip()


class SubmissionCreateResponse(BaseModel):
    id: int
    status: str
    message: str


class AdminCompanyUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=200)
    category: Optional[str] = Field(default=None, min_length=1, max_length=100)
    careers_url: Optional[str] = Field(default=None, max_length=1000)
    extra_careers_urls: Optional[list[str]] = Field(default=None, max_length=5)
    website_url: Optional[str] = Field(default=None, max_length=1000)
    verified: Optional[bool] = None
    scrape_blocked: Optional[bool] = None
    open_application: Optional[bool] = None
    priority: Optional[bool] = None
    scrape_method: Optional[str] = None
    audio_scope: Optional[str] = Field(default=None, pattern="^(native|partial|all)$")
    logo_url: Optional[str] = None
    description: Optional[str] = None
    headquarters: Optional[str] = None
    founded: Optional[int] = None

    @field_validator("extra_careers_urls")
    @classmethod
    def extra_careers_urls_items_are_bounded(
        cls, value: Optional[list[str]]
    ) -> Optional[list[str]]:
        if value is None:
            return value
        cleaned = []
        for item in value:
            stripped = item.strip()
            if len(stripped) > 1000:
                raise ValueError("extra_careers_urls items must be at most 1000 characters")
            cleaned.append(stripped)
        return cleaned


class AdminCompanyCreate(AdminCompanyUpdate):
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=100)


class ApproveRequest(BaseModel):
    expires_days: Optional[int] = Field(default=None, ge=1, le=MAX_COMMUNITY_JOB_DAYS)
    feature: Optional[bool] = None
    feature_days: Optional[int] = Field(default=None, ge=1, le=365)
    feature_indefinite: bool = False
    feature_note: Optional[str] = Field(default=None, max_length=1000)


class ApproveResponse(BaseModel):
    status: str
    job_id: Optional[int] = None
    expires_date: date
    expires_days: int
    expires_source: str
    featured: Optional[str] = None


class RejectRequest(BaseModel):
    reason: str = Field(default="", max_length=1000)


class AdminSubmission(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_name: str
    company_id: Optional[int] = None
    title: str
    description: str
    url: str
    location: Optional[str] = None
    remote: bool
    job_type: Optional[str] = None
    salary_range: Optional[str] = None
    experience_level: Optional[str] = None
    audio_domain: Optional[str] = None
    requested_days: Optional[int] = None
    feature_requested: bool = False
    feature_days: Optional[int] = None
    feature_note: Optional[str] = None
    status: str
    submitted_at: datetime
    reviewed_at: Optional[datetime] = None
    reviewed_by: Optional[str] = None
    reject_reason: Optional[str] = None


JOB_FEEDBACK_KINDS = (
    "wrong_category",
    "not_audio",
    "broken_description",
    "broken_link",
    "no_longer_available",
    "feature_request",
)
SITE_FEEDBACK_KINDS = ("company_suggestion", "general")


class JobFeedbackRequest(BaseModel):
    kind: str = Field(
        pattern=(
            "^(wrong_category|not_audio|broken_description|broken_link|"
            "no_longer_available|feature_request)$"
        )
    )
    suggested_categories: Optional[list[str]] = None
    comment: Optional[str] = Field(default=None, max_length=2000)
    feature_days: Optional[int] = Field(default=None, ge=1, le=365)
    feature_indefinite: bool = False
    feature_note: Optional[str] = Field(default=None, max_length=1000)
    submitter_email: Optional[str] = Field(default=None, max_length=320)

    @model_validator(mode="after")
    def feature_fields_only_for_requests(self) -> JobFeedbackRequest:
        if self.kind != "feature_request":
            self.feature_days = None
            self.feature_indefinite = False
            self.feature_note = None
        elif self.feature_indefinite:
            self.feature_days = None
        elif self.feature_days is None:
            self.feature_days = 30
        return self

    @field_validator("submitter_email")
    @classmethod
    def email_must_be_valid(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not EMAIL_RE.match(value):
            raise ValueError("invalid email address")
        return value

    @model_validator(mode="after")
    def wrong_category_needs_detail(self) -> JobFeedbackRequest:
        if self.kind == "wrong_category" and not self.suggested_categories and not self.comment:
            raise ValueError(
                "wrong_category feedback requires suggested_categories or comment"
            )
        return self


class SiteFeedbackRequest(BaseModel):
    kind: str = Field(pattern="^(company_suggestion|general)$")
    company_name: Optional[str] = Field(default=None, max_length=200)
    company_url: Optional[str] = Field(default=None, max_length=1000)
    comment: Optional[str] = Field(default=None, max_length=4000)
    submitter_email: Optional[str] = Field(default=None, max_length=320)
    page_path: Optional[str] = Field(default=None, max_length=300)

    @field_validator("submitter_email")
    @classmethod
    def email_must_be_valid(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not EMAIL_RE.match(value):
            raise ValueError("invalid email address")
        return value

    @field_validator("company_url")
    @classmethod
    def url_must_be_http(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not re.match(r"^https?://", value.strip()):
            raise ValueError("company_url must start with http:// or https://")
        return value

    @model_validator(mode="after")
    def kind_requires_fields(self) -> SiteFeedbackRequest:
        if self.kind == "company_suggestion" and not self.company_name:
            raise ValueError("company_suggestion feedback requires company_name")
        if self.kind == "general" and (not self.comment or len(self.comment) < 5):
            raise ValueError("general feedback requires a comment of at least 5 characters")
        return self


class FeedbackCreateResponse(BaseModel):
    id: int
    status: str
    message: str


class AdminJobRow(BaseModel):
    id: int
    title: str
    company_name: Optional[str] = None
    url: str
    location: Optional[str] = None
    source: str
    is_active: bool
    is_audio_related: bool
    relevance_score: int
    is_audio_related_override: Optional[bool] = None
    on_board: bool
    featured: bool = False
    featured_until: Optional[date] = None
    featured_note: Optional[str] = None


class AdminJobAudioUpdate(BaseModel):
    is_audio_related: Optional[bool] = None


class AdminJobFeatureUpdate(BaseModel):
    featured: bool
    days: int = Field(default=30, ge=1, le=365)
    indefinite: bool = False
    note: Optional[str] = Field(default=None, max_length=1000)


class FeedbackApproveRequest(BaseModel):
    feature_days: Optional[int] = Field(default=None, ge=1, le=365)
    feature_indefinite: bool = False
    feature_note: Optional[str] = Field(default=None, max_length=1000)


class AdminJobFeedback(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: int
    job_title: str
    company_name: Optional[str] = None
    kind: str
    suggested_categories: Optional[list[str]] = None
    comment: Optional[str] = None
    feature_days: Optional[int] = None
    feature_note: Optional[str] = None
    submitter_email: Optional[str] = None
    status: str
    submitted_at: datetime
    reviewed_at: Optional[datetime] = None
    reviewed_by: Optional[str] = None
    reject_reason: Optional[str] = None


class AdminSiteFeedback(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    company_name: Optional[str] = None
    company_url: Optional[str] = None
    comment: Optional[str] = None
    submitter_email: Optional[str] = None
    page_path: Optional[str] = None
    status: str
    submitted_at: datetime
    reviewed_at: Optional[datetime] = None
    reviewed_by: Optional[str] = None
    reject_reason: Optional[str] = None


class FeedbackApproveResponse(BaseModel):
    status: str
    applied: str


class ScrapeStatus(BaseModel):
    running: bool
    last_finished_at: Optional[datetime] = None
    recent: list["ScrapeLogEntry"] = []


class ScrapeLogEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: Optional[int] = None
    started_at: datetime
    finished_at: Optional[datetime] = None
    status: str
    jobs_found: int
    error_message: Optional[str] = None
    scrape_method: Optional[str] = None


class StatsResponse(BaseModel):
    total_active_jobs: int
    audio_related_jobs: int
    total_companies: int
    verified_companies: int
    companies_with_board_jobs: int = 0
    pending_submissions: int
    jobs_by_seniority: dict[str, int]
    jobs_by_category: dict[str, int]
    remote_jobs: int
    last_scrape_at: Optional[datetime] = None


class PageViewRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=255)
    referrer: Optional[str] = Field(None, max_length=1000)


class DailyTrafficPoint(BaseModel):
    day: str
    views: int
    visitors: int


class TrafficCountRow(BaseModel):
    label: str
    views: int
    visitors: int


class TrafficStatsResponse(BaseModel):
    days: int
    today_views: int
    today_visitors: int
    period_views: int
    period_visitors: int
    daily: list[DailyTrafficPoint]
    top_pages: list[TrafficCountRow]
    top_referrers: list[TrafficCountRow]


ScrapeStatus.model_rebuild()


class CompanyHealthRow(BaseModel):
    company_id: int
    name: str
    slug: str
    category: str
    verified: bool
    careers_url: Optional[str] = None
    last_scrape_status: Optional[str] = None
    last_scrape_at: Optional[datetime] = None
    last_jobs_found: Optional[int] = None
    consecutive_failures: int
    active_rows: int
    described_share: float
    role_share: float
    board_count: int
    grade: str
    scraped: bool
    url_shape: str
    hidden_from_board: bool


class CompanyHealthSummary(BaseModel):
    failing: int
    silent: int
    furniture: int
    thin: int
    idle: int
    healthy: int
    unscraped: int


class CompanyHealthResponse(BaseModel):
    items: list[CompanyHealthRow]
    total: int
    page: int
    per_page: int
    pages: int
    summary: CompanyHealthSummary
