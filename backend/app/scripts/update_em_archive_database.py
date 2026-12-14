"""Run through the existing OS scheduler as the API UID; never use root."""
import json
import os
import sys

from app.services.em_archive_update import DatabaseUpdater, database_lock


def emit(result, *, failed=False):
    message = json.dumps(result, sort_keys=True)
    print(message)
    try:
        import syslog
        syslog.openlog("assessor-em-antivirus")
        syslog.syslog(syslog.LOG_ERR if failed else syslog.LOG_INFO, message)
    except (ImportError, OSError):
        pass


def main():
    if os.getenv("EM_ARCHIVE_UPDATE_ENABLED") != "true":
        emit({"status": "DISABLED"})
        return 0
    try:
        # Dedicated connection holds a session advisory lock for the whole run.
        from app.db.session import engine
        with engine.connect() as connection:
            with database_lock(connection):
                result = DatabaseUpdater(os.environ["EM_ARCHIVE_CLAM_DATABASE"],
                                         os.environ["EM_ARCHIVE_UPDATE_STATE"]).run()
        emit(result)
        return 0
    except Exception:
        # Details remain in private last-status; no driver URLs or env in cron mail.
        emit({"status": "FAILED", "error": "signature_update_failed"}, failed=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
