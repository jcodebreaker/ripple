from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

MAX_SEARCHES_PER_AGENT = 10


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RIPPLE_", env_file=".env", env_ignore_empty=True, extra="ignore"
    )

    db_path: Path = Path("var/ripple.db")
    docs_dir: Path = Path("var/docs")
    host: str = "127.0.0.1"
    port: int = 8787
    research_mode: Literal["auto", "live", "offline"] = "auto"
    replay_speed: float = 1.0
    record_fixture_dir: Path | None = None
    cost_cap_usd: float = Field(default=5.0, gt=0.0)
    max_searches_per_agent: int = Field(default=3, ge=0, le=MAX_SEARCHES_PER_AGENT)
    search_provider: Literal["auto", "parallel", "anthropic", "off"] = "auto"
    search_mode: Literal["turbo", "fast", "basic", "advanced"] = "basic"
    parallel_api_key: SecretStr | None = Field(default=None, validation_alias="PARALLEL_API_KEY")
    judge_enabled: bool = True
    judge_reserve_usd: float = Field(default=1.25, ge=0.0)
    sec_user_agent: str = "Ripple research prototype contact@example.com"
    sec_max_rps: float = 8.0
    price_start: str = "2019-01-01"
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "console"
    v0_runs: int = 2000
    final_runs: int = 10000
    profile_stale_days: int = 400
    profile_refresh_deadline_s: float = 45.0
