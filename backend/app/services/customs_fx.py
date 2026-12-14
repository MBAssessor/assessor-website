"""Versioned official MISC monthly FX snapshots for the 22Σ read action.

The only network entry point is ``refresh_reference``. Request handlers read local
snapshots and never initiate a download. A failed daily check blocks rate use.
"""
from __future__ import annotations

from calendar import monthrange
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
from typing import Callable
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener, HTTPSHandler
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.db.order_submissions_repo import advisory_unlock, try_advisory_lock
from app.services.audit import log_event_system


INDEX_URL = "https://lrmuitine.lt/ext-modules/datasets/currencies/exchange-rates.html"
QUOTE_DIRECTION = "FOREIGN_CURRENCY_UNITS_PER_EUR"
MONTH_PATH = re.compile(
    r"^/mport/failai/verslui/prekiu_muitinis_ivertinimas/"
    r"euro_ir_kitu_valiutu_santykiai/"
    r"(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})\.html$"
)
MONTH_NAMES = (
    "sausio", "vasario", "kovo", "balandžio", "gegužės", "birželio",
    "liepos", "rugpjūčio", "rugsėjo", "spalio", "lapkričio", "gruodžio",
)
MAX_SOURCE_BYTES = 1024 * 1024


class FxSourceError(ValueError):
    pass


def server_day(now: datetime | None = None) -> date:
    clock = now or datetime.now(timezone.utc)
    return clock.astimezone(ZoneInfo("Europe/Vilnius")).date()


def reference_dir() -> Path:
    return Path(settings.FX_REFERENCE_DIR).resolve()


def _allowed_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"lrmuitine.lt", "www.lrmuitine.lt"}:
        raise FxSourceError("non_official_fx_url")
    if parsed.username or parsed.password or parsed.port or parsed.query or parsed.fragment:
        raise FxSourceError("unexpected_fx_url_component")
    if parsed.path != urlparse(INDEX_URL).path and not MONTH_PATH.fullmatch(parsed.path):
        raise FxSourceError("unexpected_fx_source_path")
    return url


class _OfficialRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _allowed_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def official_get(url: str) -> bytes:
    _allowed_url(url)
    opener = build_opener(_OfficialRedirects(), HTTPSHandler(context=ssl.create_default_context()))
    with opener.open(Request(url, headers={"Accept": "text/html", "User-Agent": "WebAssessor-FX/1"}), timeout=10) as response:
        _allowed_url(response.geturl())
        body = response.read(MAX_SOURCE_BYTES + 1)
    if not body or len(body) > MAX_SOURCE_BYTES:
        raise FxSourceError("invalid_fx_response_size")
    return body


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []
        self.rows: list[list[str]] = []
        self._cells: list[str] | None = None
        self._cell: list[str] | None = None
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)
        if tag == "tr":
            self._cells = []
        if tag in ("td", "th") and self._cells is not None:
            self._cell = []

    def handle_data(self, data):
        self.text.append(data)
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._cells is not None:
            self._cells.append(" ".join(" ".join(self._cell).split()))
            self._cell = None
        if tag == "tr" and self._cells is not None:
            self.rows.append(self._cells)
            self._cells = None


def _parse_page(raw: bytes) -> _Page:
    if not raw or len(raw) > MAX_SOURCE_BYTES:
        raise FxSourceError("invalid_fx_source_size")
    try:
        page = _Page()
        page.feed(raw.decode("utf-8", errors="strict"))
        page.close()
        return page
    except UnicodeError as exc:
        raise FxSourceError("invalid_fx_source_encoding") from exc


def _month_bounds(url: str) -> tuple[date, date]:
    match = MONTH_PATH.fullmatch(urlparse(_allowed_url(url)).path)
    if not match:
        raise FxSourceError("invalid_fx_month_url")
    first, last = map(date.fromisoformat, match.groups())
    if first.day != 1 or (first.year, first.month) != (last.year, last.month):
        raise FxSourceError("invalid_fx_month_bounds")
    if last.day != monthrange(first.year, first.month)[1]:
        raise FxSourceError("incomplete_fx_month_bounds")
    return first, last


def index_months(raw: bytes) -> dict[str, str]:
    page = _parse_page(raw)
    result: dict[str, str] = {}
    for href in page.links:
        url = urljoin(INDEX_URL, href)
        if not MONTH_PATH.fullmatch(urlparse(url).path):
            continue
        try:
            first, _ = _month_bounds(url)
        except FxSourceError:
            # The historic index also includes weekly pre-monthly tables.
            continue
        key = first.strftime("%Y-%m")
        if key in result and result[key] != url:
            raise FxSourceError("ambiguous_fx_month_source")
        result[key] = url
    if not result:
        raise FxSourceError("missing_fx_month_links")
    return result


def month_rates(raw: bytes, url: str) -> list[dict[str, str]]:
    first, last = _month_bounds(url)
    page = _parse_page(raw)
    full_text = " ".join(" ".join(page.text).split()).casefold()
    if f"{first.year} m. {MONTH_NAMES[first.month-1]} mėnesį" not in full_text:
        raise FxSourceError("fx_month_title_mismatch")
    if not page.rows or page.rows[0][1:3] != ["Valiutos kodas", "Valiutos vienetai už eurą"]:
        raise FxSourceError("fx_quote_direction_unverified")
    rates: list[dict[str, str]] = []
    seen: set[str] = set()
    for cells in page.rows[1:]:
        if len(cells) != 3 or not re.fullmatch(r"[A-Z]{3}", cells[1]):
            raise FxSourceError("invalid_fx_rate_row")
        currency, value = cells[1], cells[2]
        if currency in seen or not re.fullmatch(r"\d+(?:\.\d+)?", value):
            raise FxSourceError("duplicate_or_invalid_fx_rate")
        try:
            if Decimal(value) <= 0:
                raise FxSourceError("nonpositive_fx_rate")
        except InvalidOperation as exc:
            raise FxSourceError("invalid_fx_rate") from exc
        seen.add(currency)
        rates.append({"currency": currency, "rate": value, "valid_from": first.isoformat(),
                      "valid_to": last.isoformat(), "source_url": url,
                      "source_sha256": sha256(raw).hexdigest()})
    if len(rates) < 40:
        raise FxSourceError("incomplete_fx_rate_table")
    return rates


def _atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        with temp.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _snapshot_path(store: Path, version: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{64}", version):
        raise FxSourceError("invalid_fx_version")
    return store / "versions" / f"{version}.sqlite"


def _verified_snapshot(path: Path, version: str, expected_file_sha256: str | None = None
                       ) -> tuple[list[dict[str, str]], list[dict], str]:
    if not re.fullmatch(r"[a-f0-9]{64}", version):
        raise FxSourceError("invalid_fx_version")
    file_digest = sha256(path.read_bytes()).hexdigest()
    if expected_file_sha256 is not None and file_digest != expected_file_sha256:
        raise FxSourceError("fx_snapshot_file_hash_mismatch")
    with closing(sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        provenance = db.execute("SELECT version,quote_direction FROM provenance").fetchall()
        if len(provenance) != 1 or provenance[0]["version"] != version or provenance[0]["quote_direction"] != QUOTE_DIRECTION:
            raise FxSourceError("invalid_fx_snapshot_provenance")
        rows = [dict(row) for row in db.execute("SELECT currency,rate,valid_from,valid_to,source_url,source_sha256 FROM rates ORDER BY valid_from,currency")]
        sources = [dict(row) for row in db.execute("SELECT url,sha256,body FROM sources ORDER BY url")]
    source_by_url = {source["url"]: source for source in sources}
    if len(source_by_url) != len(sources):
        raise FxSourceError("duplicate_fx_snapshot_source")
    for source in sources:
        if sha256(source["body"]).hexdigest() != source["sha256"]:
            raise FxSourceError("fx_snapshot_source_hash_mismatch")
    for row in rows:
        source = source_by_url.get(row["source_url"])
        if source is None or source["sha256"] != row["source_sha256"]:
            raise FxSourceError("fx_snapshot_rate_source_mismatch")
    identity = {"rows": rows, "sources": [{"url": source["url"], "sha256": source["sha256"]} for source in sources]}
    content_version = sha256(json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    if content_version != version:
        raise FxSourceError("fx_snapshot_content_version_mismatch")
    return rows, sources, file_digest


def _old_snapshot(store: Path) -> tuple[list[dict[str, str]], list[dict]]:
    pointer = store / "current.json"
    if not pointer.is_file():
        return [], []
    current = _json(pointer)
    snap = _snapshot_path(store, current["version"])
    rows, sources, _ = _verified_snapshot(snap, current["version"], current["file_sha256"])
    return rows, sources


def _publish(store: Path, rows: list[dict[str, str]], sources: list[dict]) -> str:
    rows = sorted(rows, key=lambda row: (row["valid_from"], row["currency"]))
    sources = sorted(sources, key=lambda source: source["url"])
    # A changed official month replaces that month's prior rows. Older snapshots remain immutable.
    identity = {"rows": rows, "sources": [{k: s[k] for k in ("url", "sha256")} for s in sources]}
    version = sha256(json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    dest = _snapshot_path(store, version)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.is_file():
        temp = dest.with_name(dest.name + "." + uuid4().hex + ".tmp")
        try:
            with closing(sqlite3.connect(temp)) as db:
                db.executescript("""
                    CREATE TABLE rates(currency TEXT NOT NULL,rate TEXT NOT NULL,valid_from TEXT NOT NULL,
                      valid_to TEXT NOT NULL,source_url TEXT NOT NULL,source_sha256 TEXT NOT NULL,
                      PRIMARY KEY(currency,valid_from,valid_to));
                    CREATE TABLE sources(url TEXT PRIMARY KEY,sha256 TEXT NOT NULL,body BLOB NOT NULL);
                    CREATE TABLE provenance(version TEXT NOT NULL,quote_direction TEXT NOT NULL);
                """)
                db.executemany("INSERT INTO rates VALUES(:currency,:rate,:valid_from,:valid_to,:source_url,:source_sha256)", rows)
                db.executemany("INSERT INTO sources VALUES(:url,:sha256,:body)", sources)
                db.execute("INSERT INTO provenance VALUES(?,?)", (version, QUOTE_DIRECTION))
                db.commit()
            _verified_snapshot(temp, version)
            os.replace(temp, dest)
        finally:
            temp.unlink(missing_ok=True)
    verified_rows, verified_sources, file_digest = _verified_snapshot(dest, version)
    if verified_rows != rows or verified_sources != sources:
        raise FxSourceError("existing_fx_version_content_mismatch")
    _atomic_json(store / "current.json", {"version": version, "quote_direction": QUOTE_DIRECTION,
                                           "file_sha256": file_digest})
    return version


def _set_daily(store: Path, *, day: date, ok: bool, checked_at: str, version: str | None, reason: str | None) -> None:
    _atomic_json(store / "daily-check.json", {"day": day.isoformat(), "ok": ok,
                 "checked_at": checked_at, "version": version, "reason": reason})


def refresh_reference(*, store: Path | None = None, now: datetime | None = None,
                      fetch: Callable[[str], bytes] = official_get,
                      open_session: Callable | None = None,
                      audit: Callable[[str, dict], None] | None = None,
                      force: bool = False) -> dict:
    """One daily controlled update. PostgreSQL session lock serializes processes."""
    from app.db.session import SessionLocal

    target = (store or reference_dir()).resolve()
    day = server_day(now)
    checked_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
    session_factory = open_session or SessionLocal
    lock_db = session_factory()
    locked = False
    try:
        if lock_db.get_bind().dialect.name != "postgresql":
            raise FxSourceError("fx_update_requires_postgresql_advisory_lock")
        locked = try_advisory_lock(lock_db, key=settings.FX_REFERENCE_ADVISORY_LOCK_KEY)
        if not locked:
            return {"ok": False, "reason": "fx_check_already_running", "day": day.isoformat()}

        def emit(kind: str, meta: dict) -> None:
            if audit is not None:
                audit(kind, meta)
            else:
                with session_factory() as audit_db:
                    log_event_system(audit_db, kind, meta_dict=meta)

        try:
            if not force and (target / "daily-check.json").is_file():
                previous_check = _json(target / "daily-check.json")
                if previous_check.get("day") == day.isoformat():
                    if previous_check.get("ok") is False:
                        return {"ok": False, "day": day.isoformat(),
                                "reason": previous_check.get("reason") or "fx_daily_check_failed",
                                "checked_at": previous_check.get("checked_at"), "reused": True}
                    if previous_check.get("ok") is True:
                        current = _json(target / "current.json")
                        if current["version"] == previous_check["version"]:
                            _verified_snapshot(_snapshot_path(target, current["version"]),
                                               current["version"], current["file_sha256"])
                            return {"ok": True, "day": day.isoformat(),
                                    "version": current["version"],
                                    "checked_at": previous_check["checked_at"], "reused": True}
            emit("fx.reference_check_started", {"day": day.isoformat()})
            index_raw = fetch(INDEX_URL)
            links = index_months(index_raw)
            current_key = day.strftime("%Y-%m")
            if current_key not in links:
                raise FxSourceError("current_fx_month_not_officially_listed")
            prev = (day.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
            next_month = (day.replace(day=monthrange(day.year, day.month)[1]) + timedelta(days=1)).strftime("%Y-%m")
            selected = [links[key] for key in (prev, current_key, next_month) if key in links]
            sources = [{"url": INDEX_URL, "sha256": sha256(index_raw).hexdigest(), "body": index_raw}]
            new_rows: list[dict[str, str]] = []
            replaced: set[str] = set()
            for url in selected:
                raw = fetch(url)
                records = month_rates(raw, url)
                new_rows.extend(records)
                replaced.add(records[0]["valid_from"][:7])
                sources.append({"url": url, "sha256": sha256(raw).hexdigest(), "body": raw})
            old_rows, old_sources = _old_snapshot(target)
            retained = [row for row in old_rows if row["valid_from"][:7] not in replaced]
            newest_source_urls = {entry["url"] for entry in sources}
            retained_source_urls = {row["source_url"] for row in retained}
            sources.extend(source for source in old_sources
                           if source["url"] in retained_source_urls and source["url"] not in newest_source_urls)
            rows = retained + new_rows
            version = _publish(target, rows, sources)
            emit("fx.reference_published", {"day": day.isoformat(), "version": version,
                 "source_sha256": {s["url"]: s["sha256"] for s in sources}})
            _set_daily(target, day=day, ok=True, checked_at=checked_at, version=version, reason=None)
            return {"ok": True, "day": day.isoformat(), "version": version, "checked_at": checked_at}
        except Exception as exc:
            reason = str(exc) if isinstance(exc, FxSourceError) else type(exc).__name__
            _set_daily(target, day=day, ok=False, checked_at=checked_at, version=None, reason=reason)
            try:
                emit("fx.reference_check_failed", {"day": day.isoformat(), "reason": reason})
            except Exception:
                pass
            return {"ok": False, "day": day.isoformat(), "reason": reason, "checked_at": checked_at}
    except Exception as exc:
        reason = str(exc) if isinstance(exc, FxSourceError) else type(exc).__name__
        _set_daily(target, day=day, ok=False, checked_at=checked_at, version=None, reason=reason)
        return {"ok": False, "day": day.isoformat(), "reason": reason, "checked_at": checked_at}
    finally:
        if locked:
            try:
                advisory_unlock(lock_db, key=settings.FX_REFERENCE_ADVISORY_LOCK_KEY)
            finally:
                lock_db.close()
        else:
            lock_db.close()


def lookup_rate(currency: str, *, on: date | None = None, store: Path | None = None,
                now: datetime | None = None) -> dict:
    target = (store or reference_dir()).resolve()
    today = server_day(now)
    chosen = on or today
    code = currency.upper()
    base = {"available": False, "server_date": today.isoformat(), "on": chosen.isoformat(),
            "currency": code, "rate": None, "quote_direction": QUOTE_DIRECTION,
            "valid_from": None, "valid_to": None, "version": None, "source": None,
            "checked_at": None, "notice": None}
    try:
        check = _json(target / "daily-check.json")
        if check.get("day") != today.isoformat() or check.get("ok") is not True:
            return {**base, "notice": "Šios dienos oficialaus kursų žinyno patikra nepavyko arba neatlikta."}
        pointer = _json(target / "current.json")
        if pointer.get("version") != check.get("version"):
            raise FxSourceError("fx_check_snapshot_mismatch")
        version = pointer["version"]
        snap = _snapshot_path(target, version)
        _verified_snapshot(snap, version, pointer["file_sha256"])
        with closing(sqlite3.connect(f"file:{snap.as_posix()}?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            got = db.execute("SELECT version,quote_direction FROM provenance").fetchone()
            if not got or got["version"] != version or got["quote_direction"] != QUOTE_DIRECTION:
                raise FxSourceError("invalid_fx_snapshot_provenance")
            common = {**base, "version": version, "checked_at": check["checked_at"]}
            if code == "EUR":
                return {**common, "available": True, "rate": "1", "valid_from": chosen.isoformat(),
                        "valid_to": chosen.isoformat(), "source": {"url": None, "sha256": None,
                        "rule": "EUR=1 identity"}, "notice": "EUR tapatumo taisyklė."}
            rows = db.execute("SELECT * FROM rates WHERE currency=? AND valid_from<=? AND valid_to>=?",
                              (code, chosen.isoformat(), chosen.isoformat())).fetchall()
        if len(rows) != 1:
            return {**common, "notice": "Nerastas vienareikšmis pasirinktai datai galiojantis kursas."}
        row = dict(rows[0])
        value = format(Decimal(row["rate"]), "f").rstrip("0").rstrip(".") if "." in row["rate"] else row["rate"]
        # This is an official reference quote, not the contractual DE14 09 field.
        # Keep the verified source precision; each actual receiver validates itself.
        if not value or Decimal(value) <= 0:
            return {**common, "notice": "Netinkamas oficialaus valiutos kurso šaltinis."}
        return {**common, "available": True, "rate": value,
                "valid_from": row["valid_from"], "valid_to": row["valid_to"],
                "source": {"url": row["source_url"], "sha256": row["source_sha256"]},
                "notice": "Oficialus pasirinktos datos muitinės kursas."}
    except (OSError, KeyError, ValueError, sqlite3.Error):
        return {**base, "notice": "Kursų žinyno duomenų ar patikros būsena nepasiekiama."}
