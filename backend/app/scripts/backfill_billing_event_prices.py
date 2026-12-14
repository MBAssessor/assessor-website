from sqlalchemy import text
from app.db.session import SessionLocal

# turi sutapti su app/services/billing.py
PRICE_EX = 40.00
PRICE_RELEASE = 10.00


def main() -> None:
    db = SessionLocal()
    try:
        # EX_DECLARATION
        res1 = db.execute(
            text(
                """
                UPDATE billing_events
                SET
                    unit_price = COALESCE(unit_price, :price),
                    amount = COALESCE(amount, COALESCE(qty, 1) * :price)
                WHERE service_code = 'EX_DECLARATION'
                  AND (unit_price IS NULL OR amount IS NULL)
                """
            ),
            {"price": PRICE_EX},
        )

        # RELEASE
        res2 = db.execute(
            text(
                """
                UPDATE billing_events
                SET
                    unit_price = COALESCE(unit_price, :price),
                    amount = COALESCE(amount, COALESCE(qty, 1) * :price)
                WHERE service_code = 'RELEASE'
                  AND (unit_price IS NULL OR amount IS NULL)
                """
            ),
            {"price": PRICE_RELEASE},
        )

        db.commit()
        print(f"Backfill done. Updated EX_DECLARATION rows: {res1.rowcount}")
        print(f"Backfill done. Updated RELEASE rows: {res2.rowcount}")
        print(f"Total updated: {res1.rowcount + res2.rowcount}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
