from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    arbor_env: str = "dev"
    log_level: str = "INFO"
    wan_timeout_s: float = 2.0
    safety_policy_hash: str | None = None
    safety_policy_public_key_pem_b64: str | None = None
    safety_policy_signature_hex: str | None = None
    safety_policy_require_signature: bool = True
    database_url: str = "postgresql://arbor:arbor@localhost:5432/arbor"
    redis_url: str = "redis://localhost:6379/0"
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    alert_to_number: str = ""
    vllm_base_url: str = ""
    vllm_model: str = "arbor-wellness-v1"
    profiling_consent_max_revocation_latency_s: int = 30
    audit_log_path: str = "data/worm_audit.jsonl"

    @property
    def is_dev(self) -> bool:
        return self.arbor_env in {"dev", "test"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
