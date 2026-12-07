"""招中标配置：源库（外部 MySQL）只读；本服务自己的库 tender_db 只放统计结果、调度和出站审计。"""

from datetime import date
from functools import lru_cache

from platform_common.config import BaseServiceSettings, Environment
from pydantic import Field, field_validator, model_validator
from pydantic_settings import SettingsConfigDict


class Settings(BaseServiceSettings):
    model_config = SettingsConfigDict(env_prefix="TENDER_", env_file=".env", extra="ignore")

    service_name: str = "tender-service"
    http_port: int = 8006
    database_url: str
    iam_base_url: str = "http://iam-service:8001"
    iam_service_secret: str = ""
    iam_authorize_timeout_seconds: float = 2.0
    audit_ingest_url: str = "http://audit-service:8002"
    audit_ingest_secret: str = ""
    # 调度改计划、手动执行的审计走 Outbox，投递循环在 HTTP 进程的 lifespan 里。
    worker_poll_interval_seconds: float = 2.0
    worker_max_attempts: int = 100
    mysql_host: str = ""
    mysql_port: int = 3306
    mysql_user: str = ""
    mysql_password: str = ""
    mysql_connect_timeout: int = Field(default=5, ge=1, le=30)
    mysql_read_timeout: int = Field(default=20, ge=1, le=120)
    mysql_count_timeout: int = Field(default=120, ge=1, le=300)
    stats_cache_seconds: int = Field(default=300, ge=1)
    # 前天及更早的单天统计：入库已基本结束，只有人工处理状态还会慢慢变，缓存久一些省掉重复扫两千万行的表。
    stats_history_cache_seconds: int = Field(default=1800, ge=1)
    # 单天统计同时查源库的条数（全服务共用）；源库连接上限是每组 16 条，列表、详情还要用。
    stats_parallel: int = Field(default=4, ge=1, le=8)
    # 统计同步（tender-worker 每天跑一次）：最近这么多个采集日每次都重算（人工处理、回写多半落在近期）；
    # 已通过表这么多天内有变动的项目，所在采集日也重算（回写原始表晚于已通过表，按天往回看盖住延迟）。
    stats_recent_days: int = Field(default=30, ge=3, le=366)
    stats_signal_days: int = Field(default=7, ge=1, le=60)
    # 统计从哪天算起；空着就取源库最早的采集日期。
    stats_start_date: date | None = None
    export_max_rows: int = Field(default=50000, ge=1, le=100000)

    @field_validator("stats_start_date", mode="before")
    @classmethod
    def blank_start_date(cls, value: object) -> object:
        # compose 里没配时传的是空串：当作没设置，取源库最早的采集日期。
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def production_secret(self) -> "Settings":
        bad_secret = not self.iam_service_secret or any(
            marker in self.iam_service_secret.lower() for marker in ("dev-", "example", "changeme", "test-", "p6-only")
        )
        if self.environment == Environment.PRODUCTION and bad_secret:
            raise ValueError("生产环境必须配置有效的招中标内部调用密钥")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # 必填项从环境变量读取，mypy 只看到构造参数缺失
