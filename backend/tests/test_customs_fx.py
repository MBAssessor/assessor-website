"""Focused offline checks for approved 22Σ official monthly reference contract."""
from datetime import date, datetime, timezone
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import sqlite3
import unittest

from app.services.customs_fx import (
    INDEX_URL, FxSourceError, _allowed_url, index_months, lookup_rate,
    month_rates, refresh_reference, server_day,
)


# Public official GET bytes are pinned by SHA. The source receipts remain in
# the Codex evidence package; these local copies keep the test portable.
SOURCE = Path(__file__).parent / "fixtures" / "fx"
EXPECTED = {
    "index.html": "c64a7369f568cb0ac2aecb5bb868d6260609bd0143affc49eecdb0701e8127c6",
    "2026-09.html": "b201e6b3f0121f95802ee218d3a2433d58abca1706fc4c68b08e41a3db1cccf2",
    "2026-10.html": "a49890cc05a070481df32624755f48e164190115c82b22e4aadf8bb9c931aefa",
}
NOW = datetime(2026, 10, 16, 10, 0, tzinfo=timezone.utc)


class _Result:
    def scalar(self):
        return True


class _FakeBind:
    class dialect:
        name = "postgresql"


class _LockSession:
    def __init__(self):
        self.closed = False
        self.operations = []

    def get_bind(self):
        return _FakeBind()

    def execute(self, sql, params):
        self.operations.append(str(sql))
        return _Result()

    def close(self):
        self.closed = True


class _BusyLockSession(_LockSession):
    def execute(self, sql, params):
        self.operations.append(str(sql))
        return type("Busy", (), {"scalar": lambda self: False})()


class _NonPgSession(_LockSession):
    def get_bind(self):
        return type("Bind", (), {"dialect": type("Dialect", (), {"name": "sqlite"})()})()


class FxReferenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = {}
        for name, digest in EXPECTED.items():
            body = (SOURCE / name).read_bytes()
            assert hashlib.sha256(body).hexdigest() == digest
            cls.raw[name] = body
        cls.links = index_months(cls.raw["index.html"])

    def setUp(self):
        self.temp = TemporaryDirectory(dir=Path(__file__).parent)
        self.store = Path(self.temp.name)
        self.audit = []
        self.sessions = []

    def tearDown(self):
        self.temp.cleanup()

    def open_session(self):
        session = _LockSession()
        self.sessions.append(session)
        return session

    def fetch(self, url):
        if url == INDEX_URL:
            return self.raw["index.html"]
        for month in ("2026-09", "2026-10"):
            if url == self.links[month]:
                return self.raw[f"{month}.html"]
        raise AssertionError(f"unexpected source {url}")

    def refresh(self, fetch=None, now=NOW, force=False):
        return refresh_reference(store=self.store, now=now, fetch=fetch or self.fetch,
                                 open_session=self.open_session,
                                 audit=lambda event, meta: self.audit.append((event, meta)),
                                 force=force)

    def test_actual_official_pages_publish_both_months_and_exact_rates(self):
        result = self.refresh()
        self.assertTrue(result["ok"])
        for day, rate in ((date(2026, 9, 30), "75.58179"), (date(2026, 10, 1), "75.50519")):
            with self.subTest(day=day):
                found = lookup_rate("afn", on=day, store=self.store, now=NOW)
                self.assertTrue(found["available"])
                self.assertEqual(found["rate"], rate)
                self.assertEqual(found["quote_direction"], "FOREIGN_CURRENCY_UNITS_PER_EUR")
                self.assertEqual(found["source"]["sha256"], EXPECTED[f"{day:%Y-%m}.html"])
                self.assertEqual(found["server_date"], "2026-10-16")
        identity = lookup_rate("EUR", store=self.store, now=NOW)
        self.assertEqual(identity["rate"], "1")
        self.assertEqual(identity["source"]["rule"], "EUR=1 identity")
        self.assertEqual(len(list((self.store / "versions").glob("*.sqlite"))), 1)
        with closing(sqlite3.connect(next((self.store / "versions").glob("*.sqlite")))) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sources").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT count(*) FROM rates").fetchone()[0], 176)
        self.assertEqual([event for event, _ in self.audit], ["fx.reference_check_started", "fx.reference_published"])
        self.assertTrue(all(s.closed and len(s.operations) == 2 for s in self.sessions))

    def test_failed_same_day_check_blocks_old_immutable_version(self):
        good = self.refresh()
        before = (self.store / "versions" / (good["version"] + ".sqlite")).read_bytes()
        fail = self.refresh(fetch=lambda url: (_ for _ in ()).throw(FxSourceError("synthetic_official_get_failure")), force=True)
        self.assertFalse(fail["ok"])
        self.assertEqual((self.store / "versions" / (good["version"] + ".sqlite")).read_bytes(), before)
        self.assertFalse(lookup_rate("AFN", store=self.store, now=NOW)["available"])
        self.assertFalse(lookup_rate("EUR", store=self.store, now=NOW)["available"])
        self.assertEqual(self.audit[-1][0], "fx.reference_check_failed")
        audit_count = len(self.audit)
        retained = self.refresh(fetch=lambda url: (_ for _ in ()).throw(AssertionError("same-day failure must not redownload")))
        self.assertFalse(retained["ok"])
        self.assertTrue(retained["reused"])
        self.assertEqual(retained["reason"], "synthetic_official_get_failure")
        self.assertEqual(len(self.audit), audit_count)
        self.assertTrue(self.refresh(force=True)["ok"])
        self.assertTrue(lookup_rate("AFN", store=self.store, now=NOW)["available"])
        self.assertEqual(len(list((self.store / "versions").glob("*.sqlite"))), 1)

    def test_next_day_requires_check_and_unknown_date_has_no_fallback(self):
        self.assertTrue(self.refresh()["ok"])
        next_day = NOW.replace(day=17)
        self.assertFalse(lookup_rate("AFN", store=self.store, now=next_day)["available"])
        absent = lookup_rate("AFN", on=date(2027, 1, 1), store=self.store, now=NOW)
        self.assertFalse(absent["available"])
        self.assertIsNone(absent["rate"])
        self.assertFalse(lookup_rate("ZZZ", store=self.store, now=NOW)["available"])
        self.assertEqual(server_day(datetime(2026, 10, 16, 22, 30, tzinfo=timezone.utc)), date(2026, 10, 17))

    def test_same_day_reuses_verified_snapshot_without_network_or_new_audit(self):
        first = self.refresh()
        count = len(self.audit)
        second = self.refresh(fetch=lambda url: (_ for _ in ()).throw(AssertionError("network repeated")))
        self.assertTrue(second["ok"])
        self.assertTrue(second["reused"])
        self.assertEqual(first["version"], second["version"])
        self.assertEqual(len(self.audit), count)

    def test_tampered_snapshot_blocks_lookup_and_publication_without_pointer_swap(self):
        first = self.refresh()
        current = self.store / "current.json"
        before_pointer = current.read_bytes()
        snapshot = self.store / "versions" / (first["version"] + ".sqlite")
        original = snapshot.read_bytes()
        with closing(sqlite3.connect(snapshot)) as db:
            db.execute("UPDATE rates SET rate='75.505191' WHERE currency='AFN' AND valid_from='2026-10-01'")
            db.commit()
        self.assertFalse(lookup_rate("AFN", store=self.store, now=NOW)["available"])
        failed = self.refresh(force=True)
        self.assertFalse(failed["ok"])
        self.assertEqual(current.read_bytes(), before_pointer)
        self.assertFalse(lookup_rate("AFN", store=self.store, now=NOW)["available"])
        # Restore only this deliberately corrupted temporary fixture.
        snapshot.write_bytes(original)
        self.assertTrue(self.refresh(force=True)["ok"])
        self.assertEqual(current.read_bytes(), before_pointer)

    def test_lock_contention_does_not_mark_another_process_check_failed(self):
        self.assertTrue(self.refresh()["ok"])
        before = (self.store / "daily-check.json").read_bytes()
        blocked = refresh_reference(store=self.store, now=NOW,
                                    fetch=lambda url: (_ for _ in ()).throw(AssertionError("must not fetch")),
                                    open_session=_BusyLockSession, force=True)
        self.assertEqual(blocked["reason"], "fx_check_already_running")
        self.assertEqual((self.store / "daily-check.json").read_bytes(), before)
        self.assertTrue(lookup_rate("AFN", store=self.store, now=NOW)["available"])

    def test_non_postgresql_update_fails_closed_before_fetch(self):
        blocked = refresh_reference(store=self.store, now=NOW,
                                    fetch=lambda url: (_ for _ in ()).throw(AssertionError("must not fetch")),
                                    open_session=_NonPgSession)
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["reason"], "fx_update_requires_postgresql_advisory_lock")
        self.assertFalse(lookup_rate("AFN", store=self.store, now=NOW)["available"])

    def test_synthetic_reference_precision_is_independent_of_contractual_xml_field(self):
        # One source value changes; this is a reference quote, not DE14 09.
        for rate in ("75.505191", "75.5051917", "1234567890123"):
            with self.subTest(rate=rate):
                self.assertTrue(self.refresh(force=True)["ok"])
                before = lookup_rate("AFN", store=self.store, now=NOW)
                other_before = lookup_rate("AED", store=self.store, now=NOW)
                self.assertTrue(before["available"])

                def altered(url):
                    raw = self.fetch(url)
                    if url == self.links["2026-10"]:
                        assert raw.count(b"75.505190") == 1
                        return raw.replace(b"75.505190", rate.encode("ascii"))
                    return raw

                try:
                    self.assertTrue(self.refresh(fetch=altered, force=True)["ok"])
                    value = lookup_rate("AFN", store=self.store, now=NOW)
                    self.assertTrue(value["available"])
                    self.assertEqual(value["rate"], rate)
                    self.assertEqual(value["quote_direction"], before["quote_direction"])
                    self.assertEqual(value["on"], before["on"])
                    self.assertEqual(value["valid_from"], before["valid_from"])
                    self.assertEqual(value["valid_to"], before["valid_to"])
                    self.assertNotEqual(value["source"]["sha256"], before["source"]["sha256"])
                    other_after = lookup_rate("AED", store=self.store, now=NOW)
                    self.assertEqual(other_after["rate"], other_before["rate"])
                    self.assertTrue(lookup_rate("EUR", store=self.store, now=NOW)["available"])
                finally:
                    self.assertTrue(self.refresh(force=True)["ok"])
                    restored = lookup_rate("AFN", store=self.store, now=NOW)
                    for field in ("available", "rate", "quote_direction", "on", "valid_from", "valid_to", "version", "source"):
                        self.assertEqual(restored[field], before[field])

    def test_unofficial_redirect_target_and_mutated_heading_are_rejected(self):
        with self.assertRaises(FxSourceError):
            _allowed_url("http://www.lrmuitine.lt/mport/failai/verslui/prekiu_muitinis_ivertinimas/euro_ir_kitu_valiutu_santykiai/2026-10-01_2026-10-31.html")
        bad = self.raw["2026-10.html"].replace(b"Valiutos vienetai u\xc5\xbe eur\xc4\x85", b"Euro u\xc5\xbe valiut\xc4\x85")
        with self.assertRaises(FxSourceError):
            month_rates(bad, self.links["2026-10"])
        duplicate = self.raw["2026-10.html"].replace(b">AFN<", b">AED<")
        with self.assertRaises(FxSourceError):
            month_rates(duplicate, self.links["2026-10"])
        short = self.raw["2026-10.html"].split(b"</TR>", 12)[0] + b"</TR>"
        with self.assertRaises(FxSourceError):
            month_rates(short, self.links["2026-10"])


if __name__ == "__main__":
    unittest.main()
