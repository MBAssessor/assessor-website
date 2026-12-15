-- Used reservations may represent files even after a business rollback/crash.
-- Refuse destructive ledger reset; archive/reconcile before any explicit down.
DO $$ BEGIN
 IF to_regclass('storage_quota_reservations') IS NOT NULL THEN
  IF EXISTS (SELECT 1 FROM storage_quota_reservations LIMIT 1) THEN
   RAISE EXCEPTION 'storage_quota_used_ledger_requires_verified_archive_and_reconciliation';
  END IF;
 END IF;
END $$;
DROP TABLE IF EXISTS storage_quota_events;
DROP TABLE IF EXISTS storage_quota_reservations;
DROP TABLE IF EXISTS storage_quota_usage;
DROP TABLE IF EXISTS storage_quota_roots;
-- Keep UIDVALIDITY/cursor provenance; dropping it would permit unsafe adoption.
