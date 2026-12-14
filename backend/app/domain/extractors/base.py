from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class ExtractResult:
    fields: dict
    warnings: list[str]


class Extractor(ABC):
    @abstractmethod
    def extract(self, text: str) -> ExtractResult:
        raise NotImplementedError


def _clean_value(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.strip().split())
    return cleaned or None
