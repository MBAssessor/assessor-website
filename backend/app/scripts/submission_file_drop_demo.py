from __future__ import annotations

from pathlib import Path

from app.db.session import SessionLocal
from app.models.order import Order
from app.models.user import User
from app.services.declaration_storage import load_declaration
from app.services.submission_providers import get_provider
from app.services.submission_store import (
    add_artifact,
    artifact_path,
    create_submission,
    update_submission,
    write_artifact_text,
)
from app.services.xml_generate import generate_xml_from_data_json


def main() -> None:
    order_id = 1
    drop_path = Path(__file__).resolve().parents[3] / "storage" / "submissions" / "drop_demo"

    db = SessionLocal()
    try:
        order = db.query(Order).filter(Order.id == order_id).first()
        if not order:
            print("Order not found: order_id=1")
            return

        user = db.query(User).order_by(User.id.asc()).first()
        user_id = user.id if user else 0
    finally:
        db.close()

    submission = create_submission(
        order_id=order_id,
        provider="lan_folder",
        provider_config={"drop_path": str(drop_path), "mode": "copy"},
        payload={},
        idempotency_key=None,
        user_id=user_id,
    )

    stored = load_declaration(order_id)
    if not stored:
        print("Declaration data not found for order_id=1")
        return

    gen = generate_xml_from_data_json(message_type=stored.message_type, data_json=stored.data_json)
    write_artifact_text(submission.id, "xml/IE513.xml", gen.xml_text)
    add_artifact(submission.id, "xml/IE513.xml")
    update_submission(submission.id, status="xml_generated")

    xml_path = artifact_path(submission.id, "xml/IE513.xml")
    bundle_rel = "bundle/IE513.xml"
    bundle_path = artifact_path(submission.id, bundle_rel)
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    bundle_path.write_bytes(xml_path.read_bytes())
    add_artifact(submission.id, bundle_rel)
    update_submission(submission.id, status="bundle_ready")

    provider = get_provider("lan_folder", {"drop_path": str(drop_path), "mode": "copy"})
    provider.export_bundle(bundle_path.parent, submission.id)
    update_submission(submission.id, status="exported")

    print("Submission created:", submission.id)
    print("XML generated:", xml_path)
    print("Exported to:", drop_path / f"submission_{submission.id}")


if __name__ == "__main__":
    main()
