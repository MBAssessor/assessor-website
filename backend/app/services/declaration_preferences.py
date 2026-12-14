"""EX staff preferences: exact dated code correlations and optimistic persistence."""

from contextlib import closing
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.services.audit import log_event
from app.api.v1.endpoints.reference_data import connection


class ProcedureKey(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    profile_id: str = Field(pattern=r"^ex-ie515-3\.10$")
    declaration_type: str = Field(pattern=r"^[A-Z]{2}$")
    additional_declaration_type: str = Field(pattern=r"^[A-Z0-9]$")
    requested_procedure: str = Field(pattern=r"^[0-9]{2}$")
    previous_procedure: str = Field(pattern=r"^[0-9]{2}$")


class ProcedureFlags(BaseModel):
    model_config = ConfigDict(extra="forbid")
    business_continuity: StrictBool | None = None
    cap_pre_notification: StrictBool | None = None
    simplified_at_preferred_place: StrictBool | None = None
    simplified: StrictBool | None = None
    eidr: StrictBool | None = None
    authorised_consignee_register: StrictBool | None = None


class ProcedureEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    key: ProcedureKey
    bd_collection: str | None = Field(default=None, max_length=20, pattern=r"^[A-Za-z0-9_-]+$")
    kind: str | None = Field(default=None, pattern=r"^(Bis|Snd)$")
    flags: ProcedureFlags = Field(default_factory=ProcedureFlags)


class PreferenceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ask_bd_type: StrictBool | None = None
    additional_declaration_type_default: StrictStr | None = Field(default=None, pattern=r"^[A-Z0-9]$")
    entries: list[ProcedureEntry] = Field(default_factory=list, max_length=100)


class PreferencePut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=0, le=2147483646, strict=True)
    settings: PreferenceSettings


def _today():
    return datetime.now(ZoneInfo("Europe/Vilnius")).date().isoformat()


def _code_exists(db, list_id: str, code: str, day: str) -> bool:
    return db.execute(
        "SELECT 1 FROM entries WHERE list_id=? AND code=? "
        "AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?) LIMIT 1",
        (list_id, code, day, day),
    ).fetchone() is not None


def _correlation_exists(db, list_id: str, fields: dict[str, str], day: str) -> bool:
    rows = db.execute(
        "SELECT attributes FROM entries WHERE list_id=? "
        "AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)",
        (list_id, day, day),
    )
    return any(all(json.loads(row[0]).get(k) == value for k, value in fields.items()) for row in rows)


def validate_settings(settings: PreferenceSettings, *, day: str | None = None) -> str:
    """Fail closed if an exact EX key is absent from the installed dated lists."""
    day = day or _today()
    keys: set[tuple[str, ...]] = set()
    with closing(connection()) as db:
        code = settings.additional_declaration_type_default
        if code is not None and not _code_exists(db, "17CMP", code, day):
            raise HTTPException(422, "Papildomo deklaracijos tipo nuostata negalioja 17CMP pasirinktą dieną.")
        for entry in settings.entries:
            key = entry.key
            parts = tuple(getattr(key, field) for field in ProcedureKey.model_fields)
            if parts in keys:
                raise HTTPException(422, "Pasikartojantis procedūros nuostatų raktas.")
            keys.add(parts)
            for list_id, code in (
                ("426COM", key.declaration_type),
                ("17CMP", key.additional_declaration_type),
                ("446COM", key.requested_procedure),
                ("445COM", key.previous_procedure),
            ):
                if not _code_exists(db, list_id, code, day):
                    raise HTTPException(422, f"Kodas {code} negalioja sąraše {list_id} pasirinktą dieną.")
            if not _correlation_exists(db, "30LT", {
                "code1": key.declaration_type,
                "code2": key.additional_declaration_type,
                "code3": key.requested_procedure,
            }, day):
                raise HTTPException(422, "Deklaracijos tipo ir prašomos procedūros derinio nėra 30LT.")
            if not _correlation_exists(db, "20LT", {
                "code1": key.requested_procedure,
                "code2": key.previous_procedure,
            }, day):
                raise HTTPException(422, "Prašomos ir ankstesnės procedūros derinio nėra 20LT.")
    return day


def get_preference(db: Session, *, client_id: int, user_id: int) -> dict:
    row = db.execute(text("""SELECT version,settings_json FROM staff_declaration_preferences
        WHERE client_id=:cid AND user_id=:uid"""), {"cid": client_id, "uid": user_id}).mappings().first()
    if row is None:
        return {"version": 0, "settings": PreferenceSettings().model_dump()}
    return {"version": row["version"], "settings": PreferenceSettings.model_validate_json(row["settings_json"]).model_dump()}


def put_preference(db: Session, *, client_id: int, user_id: int,
                   payload: PreferencePut, request: Request) -> dict:
    day = validate_settings(payload.settings)
    now = datetime.utcnow()
    settings = payload.settings.model_dump()
    encoded = json.dumps(settings, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    args = {"cid": client_id, "uid": user_id, "old": payload.version,
            "new": payload.version + 1, "settings": encoded, "now": now}
    if payload.version == 0:
        result = db.execute(text("""INSERT INTO staff_declaration_preferences
            (client_id,user_id,version,settings_json,updated_at)
            VALUES(:cid,:uid,1,:settings,:now)
            ON CONFLICT (client_id,user_id) DO NOTHING"""), args)
    else:
        result = db.execute(text("""UPDATE staff_declaration_preferences
            SET version=:new,settings_json=:settings,updated_at=:now
            WHERE client_id=:cid AND user_id=:uid AND version=:old"""), args)
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "Nuostatos pasikeitė. Įkelkite naujausią versiją.")
    try:
        # log_event commits this pending update and its audit entry in one transaction.
        log_event(db, "declaration_preferences.updated", client_id, user_id, request,
                  {"previous_version": payload.version, "version": payload.version + 1,
                   "entry_count": len(settings["entries"]), "reference_day": day,
                   "additional_declaration_type_default": settings["additional_declaration_type_default"],
                   "reference_snapshot": "imdas-20260925.sqlite"})
    except Exception:
        db.rollback()
        raise
    return {"version": payload.version + 1, "settings": settings}
