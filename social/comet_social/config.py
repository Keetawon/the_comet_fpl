"""Versioned editorial policy. No credentials belong to serializable settings."""

import os
from datetime import datetime
from pathlib import Path
from typing import Literal, Self
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Mode = Literal["DRY_RUN", "REVIEW_REQUIRED", "FULL_AUTO"]
BKK = ZoneInfo("Asia/Bangkok")
ROOT = Path(__file__).resolve().parents[1]


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    mode: Mode = "DRY_RUN"
    discover: int = Field(default=1440, gt=0, le=10080)
    draft: int = Field(default=360, gt=0)
    final: int = Field(default=180, gt=0)
    publish: int = Field(default=120, gt=0)
    cutoff: int = Field(default=15, ge=1)
    lineup: int = Field(default=60, gt=0)
    finished: int = Field(default=120, gt=0)
    max_per_day: int = Field(default=5, gt=0)
    gap: int = Field(default=60, ge=0)
    group_minutes: int = Field(default=0, ge=0, le=120)
    max_album: int = Field(default=6, ge=2, le=9)
    standalone: tuple[int, ...] = ()
    priority: tuple[int, ...] = ()
    excluded: tuple[int, ...] = ()
    # Half-open intervals in minutes since local midnight.
    windows: tuple[tuple[int, int], ...] = ((0, 1440),)
    theme: str = "classic"
    style: str = "friendly"
    layout: Literal["poster", "single", "stats", "spotlight", "cover", "session"] = "poster"
    max_forecast_hours: int = Field(default=168, gt=0)
    max_export_hours: int = Field(default=168, gt=0)
    max_official_minutes: int = Field(default=90, gt=0)
    max_availability_minutes: int = Field(default=90, gt=0)
    max_news_hours: int = Field(default=168, gt=0)
    max_rest_hours: int = Field(default=72, gt=0)
    ownership_limit: float = Field(default=10, ge=0, le=100)
    min_expected_minutes: float = Field(default=45, ge=0, le=120)
    min_xp: float = 3

    @model_validator(mode="after")
    def check_order(self) -> Self:
        if not self.discover >= self.draft >= self.final >= self.publish > self.cutoff:
            raise ValueError("Invalid timeline")
        if not self.windows or not all(0 <= a < b <= 1440 for a, b in self.windows):
            raise ValueError("Invalid Bangkok editorial windows")
        return self

    def in_window(self, now: datetime) -> bool:
        t = now.astimezone(BKK)
        return any(a <= t.hour * 60 + t.minute < b for a, b in self.windows)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    series: str = "matchday"
    policy: Policy = Policy()
    directory: Path = ROOT / ".state"
    page: str = "unconfigured"
    version: str = "v27.0"
    enabled: bool = False
    stop: bool = True
    demo: bool = False
    provider: Literal["none", "openai"] = "none"
    model: str = ""
    budget: float = Field(default=0, ge=0)
    input_rate: float = Field(default=0, ge=0)
    output_rate: float = Field(default=0, ge=0)

    @property
    def scope(self) -> str:
        from .series import SERIES

        return f"{'demo' if self.demo else 'facebook'}:{self.page}:{self.series}:{SERIES[self.series].purpose}"

    @property
    def registry(self) -> Path:
        return self.directory / "assets" / "registry.json"


def load_settings() -> Settings:
    env = os.environ
    path = Path(env.get("CONTENT_CONFIG", ROOT / "editorial.yaml"))
    series = env.get("CONTENT_SERIES", "matchday")
    policy = yaml.safe_load(path.read_text("utf-8"))["series"][series]
    for name, key in {
        "PUBLISH_MODE": "mode",
        "PREMATCH_OFFSET_MINUTES": "publish",
        "MAX_POSTS_PER_DAY": "max_per_day",
        "MIN_POST_INTERVAL_MINUTES": "gap",
    }.items():
        if "CONTENT_" + name in env:
            policy[key] = env["CONTENT_" + name]
    return Settings.model_validate(
        dict(
            series=series,
            policy=policy,
            directory=Path(env.get("CONTENT_STATE", ROOT / ".state")),
            enabled=env.get("CONTENT_AUTOMATION_ENABLED") == "true",
            stop=env.get("CONTENT_EMERGENCY_STOP") != "false",
            page=env.get("FACEBOOK_PAGE_ID") or "unconfigured",
            version=env.get("FACEBOOK_GRAPH_API_VERSION", "v27.0"),
            provider=env.get("CONTENT_AI_PROVIDER", "none"),
            model=env.get("CONTENT_AI_MODEL", ""),
            budget=env.get("CONTENT_AI_DAILY_BUDGET") or 0,
            input_rate=env.get("CONTENT_AI_INPUT_USD_PER_MILLION") or 0,
            output_rate=env.get("CONTENT_AI_OUTPUT_USD_PER_MILLION") or 0,
        )
    )
