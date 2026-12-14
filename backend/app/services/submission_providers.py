from __future__ import annotations

from dataclasses import dataclass
import shutil
from pathlib import Path
from typing import Any


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProviderResult:
    exported_path: str


class SubmissionProvider:
    name: str

    def __init__(self, *, drop_path: str, mode: str = "copy") -> None:
        self.drop_path = Path(drop_path)
        self.mode = mode
        if self.mode != "copy":
            raise ProviderError("unsupported mode")

    def prepare_bundle(self, bundle_dir: Path, submission_id: int) -> Path:
        if not bundle_dir.exists():
            raise ProviderError("bundle_dir_missing")
        return bundle_dir

    def export_bundle(self, bundle_dir: Path, submission_id: int) -> ProviderResult:
        if not bundle_dir.exists():
            raise ProviderError("bundle_dir_missing")
        self.drop_path.mkdir(parents=True, exist_ok=True)
        target = self.drop_path / f"submission_{submission_id}"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(bundle_dir, target)
        return ProviderResult(exported_path=str(target))


class LanFolderProvider(SubmissionProvider):
    name = "lan_folder"


class AvildaGatewayProvider(SubmissionProvider):
    name = "avilda_gateway"


def get_provider(provider_name: str, provider_config: dict[str, Any]) -> SubmissionProvider:
    drop_path = provider_config.get("drop_path")
    mode = provider_config.get("mode", "copy")
    if not drop_path:
        raise ProviderError("missing_drop_path")

    if provider_name == LanFolderProvider.name:
        return LanFolderProvider(drop_path=drop_path, mode=mode)
    if provider_name == AvildaGatewayProvider.name:
        return AvildaGatewayProvider(drop_path=drop_path, mode=mode)
    raise ProviderError("unsupported_provider")
