from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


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
    cost_cap_usd: float = 5.0
    sec_user_agent: str = "Ripple research prototype contact@example.com"
    sec_max_rps: float = 8.0
    price_start: str = "2019-01-01"
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "console"
    use_fakes: bool = False
    v0_runs: int = 2000
    final_runs: int = 10000
