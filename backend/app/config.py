from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=str(ROOT_DIR / ".env"), extra="ignore", case_sensitive=False)
    app_name: str = "ZL Auto"
    database_url: str = f"sqlite:///{(ROOT_DIR / 'data' / 'zalo_ops.db').as_posix()}"
    gateway_base_url: str = "http://127.0.0.1:3100"
    gateway_secret: str = "e49c17b9bfa149949daf64eba221b3f1d5c838f50b3144a4826e7978598a9083"
    auto_send_reminders: bool = False
    reminder_hours_before: int = 24
    storage_dir: str = str(ROOT_DIR / "storage")
    google_service_account_file: str = ""
    google_default_sheet_id: str = ""
    google_default_drive_folder_id: str = ""
    timezone: str = "Asia/Ho_Chi_Minh"
    task_plugin_modules: str = ""
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = "claude-haiku-5-5"

settings = Settings()
