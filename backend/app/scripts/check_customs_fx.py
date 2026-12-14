"""Controlled maintenance entry point; no scheduler or declaration submission."""
import argparse
import json


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the official customs FX reference under the existing PostgreSQL advisory lock.")
    parser.add_argument("--force", action="store_true", help="Explicitly retry today's recorded check; default reuses its result.")
    args = parser.parse_args()
    try:
        from app.services.customs_fx import refresh_reference

        result = refresh_reference(force=args.force)
    except Exception as error:
        # Connection URLs, credentials and exception messages must not reach logs.
        result = {"ok": False, "reason": type(error).__name__}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
