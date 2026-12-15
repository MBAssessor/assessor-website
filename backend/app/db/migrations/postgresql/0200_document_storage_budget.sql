-- PostgreSQL only. No legacy storage is silently adopted as a zero-byte root.
CREATE TABLE IF NOT EXISTS storage_quota_roots (
 root_id VARCHAR(64) PRIMARY KEY, root_path TEXT NOT NULL UNIQUE,
 created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS storage_quota_usage (
 root_id VARCHAR(64) NOT NULL REFERENCES storage_quota_roots(root_id),
 scope VARCHAR(16) NOT NULL CHECK(scope IN ('global','mailbox','sender','client')),
 scope_key VARCHAR(64) NOT NULL,
 reserved_bytes BIGINT NOT NULL DEFAULT 0 CHECK(reserved_bytes >= 0),
 reserved_jobs BIGINT NOT NULL DEFAULT 0 CHECK(reserved_jobs >= 0),
 PRIMARY KEY(root_id,scope,scope_key)
);
CREATE TABLE IF NOT EXISTS storage_quota_reservations (
 id VARCHAR(32) PRIMARY KEY,
 root_id VARCHAR(64) NOT NULL REFERENCES storage_quota_roots(root_id),
 relative_path VARCHAR(1024) NOT NULL,
 file_bytes BIGINT NOT NULL CHECK(file_bytes > 0),
 reserved_bytes BIGINT NOT NULL CHECK(reserved_bytes >= file_bytes),
 reserved_jobs BIGINT NOT NULL CHECK(reserved_jobs >= 0),
 publication_bytes BIGINT NOT NULL DEFAULT 0 CHECK(publication_bytes >= 0),
 publication_path TEXT,
 job_claimed BOOLEAN NOT NULL DEFAULT FALSE,
 scope_context JSONB NOT NULL DEFAULT '{}',
 state VARCHAR(16) NOT NULL CHECK(state IN ('RESERVED','WRITTEN')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(root_id,relative_path), UNIQUE(root_id,publication_path)
);
CREATE TABLE IF NOT EXISTS storage_quota_events (
 id BIGSERIAL PRIMARY KEY,
 reservation_id VARCHAR(32) NOT NULL REFERENCES storage_quota_reservations(id),
 event_type VARCHAR(32) NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
ALTER TABLE imap_mailboxes ADD COLUMN IF NOT EXISTS uid_validity BIGINT;
ALTER TABLE imap_mailboxes ALTER COLUMN last_uid TYPE BIGINT;
