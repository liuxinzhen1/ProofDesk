from pathlib import Path

from app.core.config import settings


def ensure_storage_dirs() -> None:
    for path in (
        settings.template_storage_path,
        settings.generated_storage_path,
        settings.export_storage_path,
    ):
        Path(path).mkdir(parents=True, exist_ok=True)
