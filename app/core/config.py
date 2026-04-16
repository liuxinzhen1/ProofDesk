from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "proofdesk"
    app_env: str = "local"
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    debug: bool = False

    database_url: str = "sqlite:///./proofdesk.db"
    storage_root: str = "./storage"

    deepseek_api_base: str = "https://api.deepseek.com"
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"
    deepseek_timeout_seconds: int = 120

    feishu_api_base: str = "https://open.feishu.cn"
    feishu_app_id: str = ""
    feishu_app_secret: str = ""
    feishu_verification_token: str = ""
    feishu_encrypt_key: str = ""
    feishu_tenant_access_token: str = ""
    feishu_receive_id_type: str = "chat_id"
    feishu_token_cache_seconds: int = 5400
    feishu_enable_long_connection: bool = True
    feishu_processing_emoji_type: str = "SMILE"
    image_ocr_enabled: bool = True
    image_ocr_max_bytes: int = 5242880

    default_company_name: str = ""
    default_language: str = "zh-CN"
    default_issue_date_format: str = "%Y-%m-%d"

    @property
    def storage_root_path(self) -> Path:
        return Path(self.storage_root).resolve()

    @property
    def template_storage_path(self) -> Path:
        return self.storage_root_path / "templates"

    @property
    def generated_storage_path(self) -> Path:
        return self.storage_root_path / "generated"

    @property
    def export_storage_path(self) -> Path:
        return self.storage_root_path / "exports"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
