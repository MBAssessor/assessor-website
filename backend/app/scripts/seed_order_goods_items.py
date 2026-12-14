from __future__ import annotations

from app.db.session import SessionLocal
from app.models.order_goods_item import OrderGoodsItem


def main() -> None:
    db = SessionLocal()
    try:
        order_id = 1
        existing = (
            db.query(OrderGoodsItem)
            .filter(OrderGoodsItem.order_id == order_id)
            .order_by(OrderGoodsItem.line_no.asc())
            .all()
        )
        if existing:
            print(f"Order {order_id} already has goods items: {len(existing)}")
            return

        items = [
            OrderGoodsItem(
                order_id=order_id,
                line_no=1,
                description="POC goods item 1",
                hs_code="01012100",
                net_weight_kg=100.0,
                gross_weight_kg=120.0,
                origin_country_code="LT",
            ),
            OrderGoodsItem(
                order_id=order_id,
                line_no=2,
                description="POC goods item 2",
                hs_code="02013000",
                net_weight_kg=50.0,
                gross_weight_kg=60.0,
                origin_country_code="LT",
            ),
        ]
        db.add_all(items)
        db.commit()
        print("Seeded goods items for order_id=1")
    finally:
        db.close()


if __name__ == "__main__":
    main()
