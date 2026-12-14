from __future__ import annotations

from typing import Iterable

from sqlalchemy import text

from app.db.session import SessionLocal
from app.services.declaration_storage import load_declaration
from app.services.xml_generate import generate_xml_from_data_json
from app.services.imdas_ie513_validate import validate_ie513_ex
from app.models.order_goods_item import OrderGoodsItem


def _get_dataset_orders(db) -> list[int]:
    rows = db.execute(
        text("SELECT id FROM orders WHERE order_no LIKE 'POC-EX-%' ORDER BY id ASC")
    ).fetchall()
    return [int(r[0]) for r in rows]


def _result_label(ok: bool, warns: int, errors: int) -> str:
    if errors > 0:
        return "ERROR"
    if warns > 0:
        return "WARN"
    return "OK"


def main() -> int:
    db = SessionLocal()
    try:
        order_ids = _get_dataset_orders(db)
        if not order_ids:
            print("No dataset orders found. Run seed_imdas_ie513_dataset first.")
            return 2

        print("order_id | result | warn_count | error_count")
        has_error = False

        for oid in order_ids:
            stored = load_declaration(oid)
            if not stored:
                # fallback: minimal data_json to allow generator run
                stored = type("Obj", (), {"message_type": "IE513", "data_json": {}})()

            # inject goods items from DB into data_json (like endpoint)
            data_json = dict(stored.data_json or {})
            goods_items = (
                db.query(OrderGoodsItem)
                .filter(OrderGoodsItem.order_id == oid)
                .order_by(OrderGoodsItem.line_no.asc())
                .all()
            )
            if goods_items:
                mapped_items = []
                for gi in goods_items:
                    hs = (gi.hs_code or "").strip() or None
                    hs_sub = hs[:4] if hs and len(hs) >= 4 else None
                    mapped_items.append(
                        {
                            "goods_item_number": str(gi.line_no),
                            "description": gi.description,
                            "commodity_code": {
                                "cn_code": hs,
                                "hs_subheading": hs_sub,
                            },
                            "masses": {
                                "gross": gi.gross_weight_kg,
                                "net": gi.net_weight_kg,
                            },
                            "country_of_origin": gi.origin_country_code,
                            "procedure": {"requested": "", "previous": ""},
                            "packaging": [],
                        }
                    )
                data_json["items"] = mapped_items

            gen = generate_xml_from_data_json(message_type=stored.message_type, data_json=data_json)
            v = validate_ie513_ex(gen.xml_text)

            errors = [e for e in v.get("errors", []) if e.get("severity") == "error"]
            warns = [e for e in v.get("errors", []) if e.get("severity") == "warn"]
            result = _result_label(v.get("ok", False), len(warns), len(errors))
            if result == "ERROR":
                has_error = True

            print(f"{oid} | {result} | {len(warns)} | {len(errors)}")

        return 1 if has_error else 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
