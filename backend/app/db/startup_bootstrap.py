"""Development-only SQLite bootstrap; PostgreSQL DDL belongs to migrations."""


def require_preparation_review_only(settings):
    """This release permits human review/Apply, never final-authority activation.

    Check the effective settings inside the actual service process, including
    systemd overrides. Old rollback config has neither flag and remains safe.
    """
    for name in ("PREPARATION_FINAL_AUTHORITY_ENABLED",
                 "PREPARATION_FORM_REVIEW_COMPLETION_ENABLED"):
        if getattr(settings, name, False) is not False:
            raise RuntimeError("preparation_review_only_requires_authority_flags_off:" + name)


def bootstrap_development_schema(engine, metadata, ensure_clients_columns, settings):
    development_sqlite = (engine.dialect.name == "sqlite"
                          and str(settings.ENV).lower() in {"dev", "test"})
    if settings.DEV_DB_SELF_HEAL and not development_sqlite:
        raise RuntimeError("dev_db_self_heal_requires_development_sqlite")
    if not development_sqlite:
        return []
    metadata.create_all(bind=engine)
    ensure_clients_columns()
    if settings.DEV_DB_SELF_HEAL:
        from app.scripts.dev_db_self_heal_sqlite import repair_sqlite_schema
        return repair_sqlite_schema()
    return []
