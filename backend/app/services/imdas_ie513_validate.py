from __future__ import annotations

from typing import Any
import xml.etree.ElementTree as ET

from app.services.imdas_classifiers import get_codes


def _is_iso_datetime(val: str) -> bool:
    try:
        # accept "Z" by replacing
        if val.endswith("Z"):
            val = val.replace("Z", "+00:00")
        from datetime import datetime

        datetime.fromisoformat(val)
        return True
    except Exception:
        return False


def validate_ie513_ex(xml_text: str) -> dict[str, Any]:
    """
    Minimal IE513 XML validator (POC).
    Returns:
    {
      "ok": bool,
      "errors": [{"path": "...", "message": "...", "severity": "error|warn"}]
    }
    """
    errors: list[dict[str, str]] = []

    def add(path: str, message: str, severity: str = "error", code: str | None = None) -> None:
        errors.append(
            {
                "path": path,
                "message": message,
                "severity": severity,
                "code": code or "IE513.UNKNOWN",
            }
        )

    def _hs_code_ok(code: str) -> bool:
        if not code.isdigit():
            return False
        return 6 <= len(code) <= 10

    try:
        root = ET.fromstring(xml_text)
    except Exception as e:
        add("/", f"Invalid XML: {e}")
        return {"ok": False, "errors": errors}

    # Namespace handling
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}", 1)[0][1:]
    nsmap = {"ns": ns} if ns else {}

    def find_text(path: str) -> str | None:
        if ns:
            el = root.find(path.replace("/", "/ns:"), nsmap)
        else:
            el = root.find(path)
        if el is None:
            return None
        txt = (el.text or "").strip()
        return txt if txt else None

    def find_any(path: str) -> ET.Element | None:
        if ns:
            return root.find(path.replace("/", "/ns:"), nsmap)
        return root.find(path)

    # Required fields (POC)
    msg_id = find_text("./messageIdentification")
    if not msg_id:
        add("/IE513/messageIdentification", "Trūksta messageIdentification", "error", "IE513.HDR.MISSING_MESSAGE_ID")

    msg_sender = find_text("./messageSender")
    if not msg_sender:
        add("/IE513/messageSender", "Trūksta messageSender", "error", "IE513.HDR.MISSING_MESSAGE_SENDER")

    prep_dt = find_text("./preparationDateAndTime")
    if not prep_dt:
        add(
            "/IE513/preparationDateAndTime",
            "Trūksta preparationDateAndTime",
            "error",
            "IE513.HDR.MISSING_PREP_DT",
        )
    elif not _is_iso_datetime(prep_dt):
        add(
            "/IE513/preparationDateAndTime",
            "Netinkamas datos formatas (ISO-8601)",
            "error",
            "IE513.HDR.INVALID_PREP_DT",
        )

    goods_item = find_any(".//GoodsItem")
    if goods_item is None:
        add(
            "/IE513/Declaration/GoodsShipment/GoodsItem",
            "Nėra goods item",
            "error",
            "IE513.GOODS.NO_ITEMS",
        )
    else:
        desc = goods_item.findtext(".//descriptionOfGoods", default="").strip()
        cn_code = goods_item.findtext(".//combinedNomenclatureCode", default="").strip()
        if desc.startswith("TODO") or cn_code == "00000000":
            add(
                "/IE513/Declaration/GoodsShipment/GoodsItem",
                "Naudojamas testinis goods item (stub)",
                severity="warn",
                code="IE513.GOODS.STUB_ITEM",
            )
        if not desc or len(desc) < 3:
            add(
                "/IE513/Declaration/GoodsShipment/GoodsItem/descriptionOfGoods",
                "Trūksta prekės aprašymo",
                "error",
                "IE513.GOODS.MISSING_DESC",
            )
        if cn_code and not _hs_code_ok(cn_code):
            add(
                "/IE513/Declaration/GoodsShipment/GoodsItem/CommodityCode/combinedNomenclatureCode",
                f"Netinkamas HS kodas: {cn_code}",
                severity="warn",
                code="IE513.GOODS.INVALID_HS_CODE",
            )

        # weights: gross >= net
        try:
            gross = goods_item.findtext(".//grossMass")
            net = goods_item.findtext(".//netMass")
            if gross and net:
                g = float(gross)
                n = float(net)
                if g < n:
                    add(
                        "/IE513/Declaration/GoodsShipment/GoodsItem",
                        "Bruto masė mažesnė už netto",
                        "error",
                        "IE513.GOODS.WEIGHT_MISMATCH",
                    )
        except Exception:
            pass

    # Currency check (MVP)
    cur = find_text(".//invoiceCurrency") or "EUR"
    try:
        codes = get_codes("currencies")
        if cur not in codes:
            add(
                "/IE513/Declaration/invoiceCurrency",
                f"Nerastas valiutos kodas: {cur}",
                severity="warn",
                code="IE513.CLASSIFIER.CURRENCY_NOT_FOUND",
            )
    except FileNotFoundError:
        add(
            "/classifiers/currencies",
            "Nerastas valiutų klasifikatorius (cache)",
            severity="warn",
            code="IE513.CLASSIFIER.CURRENCY_CACHE_MISSING",
        )
    except Exception:
        add(
            "/classifiers/currencies",
            "Klaida skaitant valiutų klasifikatorių",
            severity="warn",
            code="IE513.CLASSIFIER.CURRENCY_READ_ERROR",
        )

    # origin country classifier check (if present)
    origin = goods_item.findtext(".//countryOfOrigin", default="").strip() if goods_item is not None else ""
    if origin:
        try:
            codes = get_codes("countries")
            if origin not in codes:
                add(
                    "/IE513/Declaration/GoodsShipment/GoodsItem/countryOfOrigin",
                    f"Nerastas šalies kodas: {origin}",
                    severity="warn",
                    code="IE513.CLASSIFIER.COUNTRY_NOT_FOUND",
                )
        except FileNotFoundError:
            add(
                "/classifiers/countries",
                "Nerastas šalių klasifikatorius (cache)",
                severity="warn",
                code="IE513.CLASSIFIER.COUNTRY_CACHE_MISSING",
            )
        except Exception:
            add(
                "/classifiers/countries",
                "Klaida skaitant šalių klasifikatorių",
                severity="warn",
                code="IE513.CLASSIFIER.COUNTRY_READ_ERROR",
            )

    ok = not any(e.get("severity") == "error" for e in errors)
    return {"ok": ok, "errors": errors}
