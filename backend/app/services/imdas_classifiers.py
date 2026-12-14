from __future__ import annotations

from pathlib import Path
from typing import Any
import urllib.request
import xml.etree.ElementTree as ET


CLASSIFIERS_DIR = Path("backend/storage/classifiers")

# URLs are expected to be configured externally (env or config).
# Keep placeholders here and override in script.
CLASSIFIER_MAP: dict[str, dict[str, str]] = {
    "countries": {"filename": "countries.xml"},
    "currencies": {"filename": "currencies.xml"},
}


def download_classifier(url: str, dest_path: Path) -> None:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, dest_path)  # nosec - controlled URL


def load_classifier_xml(path: Path) -> ET.ElementTree:
    return ET.parse(path)


def _extract_codes(tree: ET.ElementTree) -> list[str]:
    root = tree.getroot()
    codes: list[str] = []
    for el in root.iter():
        tag = el.tag.split("}")[-1].lower()
        if tag == "code":
            txt = (el.text or "").strip()
            if txt:
                codes.append(txt)
        else:
            # also support attribute-based codes
            if "code" in el.attrib:
                txt = (el.attrib.get("code") or "").strip()
                if txt:
                    codes.append(txt)
    return list(dict.fromkeys(codes))


def get_codes(classifier_name: str) -> list[str]:
    cfg = CLASSIFIER_MAP.get(classifier_name)
    if not cfg:
        raise ValueError(f"Unknown classifier: {classifier_name}")
    path = CLASSIFIERS_DIR / cfg["filename"]
    if not path.exists():
        raise FileNotFoundError(str(path))
    tree = load_classifier_xml(path)
    return _extract_codes(tree)

