from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    """Centralized application settings loaded from environment variables."""
    app_name:str="InvestIQ"
    app_env:str="development"
    debug:bool=True
    log_level:str="INFO"
    database_url:str="sqlite:///./investiq.db"
    default_risk_free_rate:int=252
    default_benchmark:str="^NSEI"
    cors_origins:str="http://localhost:5173, http://127.0.0.1:5173"
    reports_dir:str="./generated_reports"

    model_config=SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def cors_origin_list(self)->List[str]:
        return [
            origin.strip() 
            for origin in self.cors_origins.split(",") 
            if origin.strip()]

    @property
    def reports_path(self)->Path:
        path=Path(self.reports_dir)
        path.mkdir(parents=True,exist_ok=True)
        return path

@lru_cache
def get_settings()->Settings:
    return Settings()


