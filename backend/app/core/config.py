import os
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Always load .env from backend/.env (independent of working directory)
_BACKEND_DIR = Path(__file__).resolve().parents[2]  # .../backend
_REPO_ROOT = _BACKEND_DIR.parent
_ENV_FILE = _BACKEND_DIR / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Assessor API"
    ENV: str = "dev"
    DATABASE_URL: str = "sqlite:///./assessor.db"
    DEV_DB_SELF_HEAL: bool = False
    PREPARATION_FINAL_AUTHORITY_ENABLED: bool = False
    PREPARATION_FORM_REVIEW_COMPLETION_ENABLED: bool = False
    CORS_ALLOW_ORIGINS: str = ""
    CORS_ALLOW_CREDENTIALS: bool = True

    SESSION_COOKIE_SECURE: bool | None = None
    SESSION_COOKIE_SAMESITE: str = "lax"
    SESSION_COOKIE_DOMAIN: str | None = None

    # Email (MVP)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    CORRESPONDENCE_MONITOR_ENABLED: bool = False
    CORRESPONDENCE_AUTO_SEND_ENABLED: bool = False
    CORRESPONDENCE_REPLY_TO: str = ""

    # For links in emails (portal URL)
    APP_BASE_URL: str = "http://127.0.0.1:5173"

    # iMDAS defaults (POC/MVP)
    IMDAS_MESSAGE_SENDER: str = "ASS"
    IMDAS_DEFAULT_CURRENCY: str = "EUR"
    IMDAS_MODE: str = "mock"
    IMDAS_BASE_URL: str = ""
    IMDAS_VALIDATE_PATH: str = "/validate"
    IMDAS_MTLS_CERT_PATH: str = ""
    IMDAS_MTLS_KEY_PATH: str = ""
    IMDAS_TIMEOUT_SECONDS: int = 20
    IMDAS_XSD_SNAPSHOT_DIR: str = str(
        _REPO_ROOT / "docs" / "integrations" / "customs" / "xsd_snapshots"
    )
    EMVARTAI_BASE_URL: str | None = None
    EMVARTAI_CLIENT_CERT: str | None = None
    EMVARTAI_CLIENT_KEY: str | None = None
    EMVARTAI_CA_BUNDLE: str | None = None
    EMVARTAI_MOCK_ENABLED: bool = False
    EMVARTAI_MOCK_TICKET: str = "mock-ticket"
    EMVARTAI_SOAP_ENABLED: bool = False
    EMVARTAI_WSDL_PATH: str | None = None
    EMVARTAI_SOAP_TIMEOUT_SECONDS: int = 30
    EM_VARTAI_STUB_ENABLED: bool = False
    EM_VARTAI_S2S_URL: str = ""
    EM_VARTAI_ENDPOINT_URL: str = ""
    EM_VARTAI_SOAP_ACTION: str = ""
    EM_VARTAI_OPERATION: str = ""
    EM_VARTAI_NETWORK_ENABLED: bool = False
    EM_VARTAI_TIMEOUT_SECONDS: int = 30
    EM_VARTAI_VERIFY_TLS: bool = True
    EM_VARTAI_CLIENT_CERT: str = ""
    EM_VARTAI_CLIENT_KEY: str = ""
    EM_VARTAI_CA_BUNDLE: str = ""
    EM_VARTAI_CERT_PATH: str = ""
    EM_VARTAI_KEY_PATH: str = ""
    # Legacy aliases (kept for backward compatibility)
    EM_VARTAI_CLIENT_CERT_PATH: str = ""
    EM_VARTAI_CLIENT_KEY_PATH: str = ""
    EM_VARTAI_CA_BUNDLE_PATH: str = ""

    # Observability / logging
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = "json"  # json | plain
    WORKER_HEARTBEAT_STALE_SECONDS: int = 300
    APP_GIT_SHA: str = "unknown"
    APP_BUILD_TIME: str = "unknown"

    # Security hardening v2
    RATE_LIMIT_LOGIN_LIMIT: int = 5
    RATE_LIMIT_LOGIN_WINDOW_SECONDS: int = 300
    RATE_LIMIT_SUBMISSIONS_LIMIT: int = 30
    RATE_LIMIT_SUBMISSIONS_WINDOW_SECONDS: int = 300
    RATE_LIMIT_ACCOUNTING_EXPORT_LIMIT: int = 10
    RATE_LIMIT_ACCOUNTING_EXPORT_WINDOW_SECONDS: int = 300
    RATE_LIMIT_DOWNLOAD_LIMIT: int = 120
    RATE_LIMIT_DOWNLOAD_WINDOW_SECONDS: int = 300
    LOGIN_BRUTE_FORCE_LIMIT: int = 5
    LOGIN_BRUTE_FORCE_WINDOW_SECONDS: int = 600
    # Environment overrides may lower these limits, but cannot weaken the hard ceilings.
    REQUEST_BODY_MAX_BYTES: int = Field(default=32 * 1024 * 1024, gt=0, le=32 * 1024 * 1024)
    LOGIN_REQUEST_BODY_MAX_BYTES: int = Field(default=8 * 1024, gt=0, le=8 * 1024)

    # Runtime storage
    IMAP_STORAGE_DIR: str = str(_REPO_ROOT / ".runtime" / "storage")
    IMAP_STORAGE_ROOT: str | None = None
    IMAP_INGEST_LOG_SKIPS: bool = True
    # Persistent physical-byte/job budgets; RAW, TEMP and published copies all
    # consume capacity. No automatic deletion or reservation refund is enabled.
    STORAGE_QUOTA_GLOBAL_BYTES: int = 1024 * 1024 * 1024
    STORAGE_QUOTA_MAILBOX_BYTES: int = 256 * 1024 * 1024
    STORAGE_QUOTA_SENDER_BYTES: int = 64 * 1024 * 1024
    STORAGE_QUOTA_CLIENT_BYTES: int = 256 * 1024 * 1024
    STORAGE_QUOTA_GLOBAL_JOBS: int = 10000
    STORAGE_QUOTA_MAILBOX_JOBS: int = 2000
    STORAGE_QUOTA_SENDER_JOBS: int = 500
    STORAGE_QUOTA_CLIENT_JOBS: int = 2000
    STORAGE_QUOTA_MIN_FREE_BYTES: int = 256 * 1024 * 1024
    # Official customs FX tables, separate from immutable iMDAS/NTKS code lists.
    FX_REFERENCE_ENABLED: bool = False
    FX_REFERENCE_DIR: str = str(_REPO_ROOT / ".runtime" / "storage" / "reference-data" / "fx")
    FX_REFERENCE_ADVISORY_LOCK_KEY: int = 22120261016
    INBOUND_AUTO_ASSIGN_CLIENT: bool = False
    INBOUND_AUTO_CREATE_ORDER: bool = False
    INBOUND_AUTO_LINK_DOCUMENTS: bool = False
    INBOUND_AUTO_CLASSIFY_DOCUMENTS: bool = False
    DRAFT_UPLOAD_MAX_BYTES: int = 10 * 1024 * 1024
    DRAFT_UPLOAD_MAX_FILE_BYTES: int = 25 * 1024 * 1024
    DRAFT_TEXT_EXTRACT_MAX_BYTES: int = 5 * 1024 * 1024
    AI_ASSIST_ENABLED: bool = False
    D2_DOCUMENT_JOBS_ENABLED: bool = False
    AI_ASSIST_MAX_INPUT_CHARS: int = 30000
    OPENAI_API_KEY: str | None = None
    AI_ASSIST_MODEL: str = "gpt-5-mini"
    AI_ASSIST_OPENAI_TIMEOUT_SECONDS: int = 20
    AI_ASSIST_OPENAI_MAX_OUTPUT_TOKENS: int = 800
    DECLARATION_ATTACHMENT_MAX_BYTES: int = 15 * 1024 * 1024
    DECLARATION_ATTACHMENTS_DIRNAME: str = "declarations/attachments"
    SUBMISSION_EXPORT_KILL_SWITCH: bool = True
    SUBMISSION_AUTOPILOT_ENABLED: bool = False
    SUBMISSION_SOFT_APPROVAL_REQUIRED: bool = True
    SUBMISSION_ORCHESTRATOR_ENABLED: bool = True
    SUBMISSION_MAX_RETRIES: int = 3
    SUBMISSION_PROVIDER: str = "null"
    ALLOW_SUBMIT: bool = False
    SUBMISSION_DRY_RUN: bool = True
    SUBMIT_ARMED: bool = False
    SUBMIT_REQUIRE_VALIDATION_OK: bool = True
    SUBMIT_REQUIRE_MISSING_FIELDS_EMPTY: bool = True
    SUBMIT_REQUIRE_LATEST_REVISION: bool = True
    METRICS_VALIDATED_FAILED_WARN_THRESHOLD: int = 20
    METRICS_VALIDATED_FAILED_WINDOW_MINUTES: int = 30
    METRICS_LRN_WARN_THRESHOLD: int = 90000
    ALERTS_ENABLED: bool = False
    ALERT_EMAIL_ENABLED: bool = False
    ALERT_EMAIL_TO: str = ""
    ALERT_DEDUP_WINDOW_MINUTES: int = 60
    ALERT_SCHEDULER_ERROR_REPEAT_THRESHOLD: int = 5
    REMOTE_POLL_SCHEDULER_ENABLED: bool = False
    REMOTE_POLL_SCHEDULER_INTERVAL_SECONDS: int = 30
    REMOTE_POLL_SCHEDULER_BATCH_SIZE: int = 50
    REMOTE_POLL_BACKOFF_BASE_SECONDS: int = 60
    REMOTE_POLL_BACKOFF_MAX_SECONDS: int = 3600
    REMOTE_POLL_ADVISORY_LOCK_KEY: int = 2300301
    BAP_AUTOMATIC_RESPONSE_READ_ENABLED: bool = False
    EM_VARTAI_SYNC_ENABLED: bool = False
    EM_VARTAI_SYNC_INTERVAL_SECONDS: int = 30
    EM_VARTAI_SYNC_BATCH_SIZE: int = 50
    EM_VARTAI_SYNC_ADVISORY_LOCK_KEY: int = -5182462739996206520
    AUDIT_RETENTION_ENABLED: bool = False
    AUDIT_RETENTION_DAYS: int = 365
    AUDIT_RETENTION_DRY_RUN: bool = True
    AUDIT_RETENTION_BATCH_SIZE: int = 5000
    AUDIT_ARCHIVE_DIR: str = "/srv/audit_archive"
    AUDIT_RETENTION_RUN_HOUR: int = 3
    AUDIT_RETENTION_ADVISORY_LOCK_KEY: int = 2600302

    # BAP Certificate Storage (Phase 28A.7.1)
    BAP_STORAGE_DIR: str = str(_REPO_ROOT / "storage" / "bap")
    BAP_CERT_MAX_FILE_BYTES: int = 5 * 1024 * 1024  # 5MB max per file


settings = Settings()


def get_imap_storage_dir(cfg: Settings | None = None) -> Path:
    active = cfg or settings
    raw_primary_env = (os.getenv("IMAP_STORAGE_DIR") or "").strip()
    if raw_primary_env:
        return Path(raw_primary_env).resolve()
    raw_legacy = ((active.IMAP_STORAGE_ROOT or "") if active.IMAP_STORAGE_ROOT else "").strip()
    if raw_legacy:
        return Path(raw_legacy).resolve()
    raw_primary = (active.IMAP_STORAGE_DIR or "").strip()
    if raw_primary:
        return Path(raw_primary).resolve()
    return (_REPO_ROOT / ".runtime" / "storage").resolve()


def get_bap_storage_dir(cfg: Settings | None = None) -> Path:
    active = cfg or settings
    raw_env = (os.getenv("BAP_STORAGE_DIR") or "").strip()
    if raw_env:
        return Path(raw_env).resolve()
    raw_config = (active.BAP_STORAGE_DIR or "").strip()
    if raw_config:
        return Path(raw_config).resolve()
    return (_REPO_ROOT / "storage" / "bap").resolve()
