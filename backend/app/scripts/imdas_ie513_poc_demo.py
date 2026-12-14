from __future__ import annotations

from pathlib import Path

from app.db.session import SessionLocal
from app.models.order_goods_item import OrderGoodsItem
from app.services.imdas_classifiers import CLASSIFIERS_DIR
from app.services.xml_generate import generate_xml_from_data_json
from app.services.imdas_ie513_validate import validate_ie513_ex
from app.services.declaration_storage import load_declaration


def _ensure_goods_items(order_id: int) -> None:
    db = SessionLocal()
    try:
        existing = (
            db.query(OrderGoodsItem)
            .filter(OrderGoodsItem.order_id == order_id)
            .order_by(OrderGoodsItem.line_no.asc())
            .all()
        )
        if existing:
            return
        from app.scripts.seed_order_goods_items import main as seed_main

        seed_main()
    finally:
        db.close()


def _check_classifiers() -> bool:
    currencies = CLASSIFIERS_DIR / "currencies.xml"
    countries = CLASSIFIERS_DIR / "countries.xml"
    if not currencies.exists() or not countries.exists():
        print("Classifier cache missing.")
        print("Download first:")
        print("  $env:IMDAS_COUNTRIES_URL = \"<URL>\"")
        print("  $env:IMDAS_CURRENCIES_URL = \"<URL>\"")
        print("  python -m app.scripts.download_imdas_classifiers")
        return False
    return True


def main() -> None:
    order_id = 1
    if not _check_classifiers():
        return

    _ensure_goods_items(order_id)

    stored = load_declaration(order_id)
    if not stored:
        print("Declaration data not found for order_id=1")
        return

    gen = generate_xml_from_data_json(message_type=stored.message_type, data_json=stored.data_json)
    xml_text = gen.xml_text

    print("XML generated: OK")

    v = validate_ie513_ex(xml_text)
    if v.get("ok"):
        print("Validation: OK")
    else:
        print("Validation: WARN")
        for e in v.get("errors", []):
            sev = e.get("severity", "error")
            print(f"- [{sev}] {e.get('path')}: {e.get('message')}")


if __name__ == "__main__":
    main()
