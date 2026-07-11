from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

RunMode = Literal["all", "api", "worker"]


def _expand_path(value: str) -> Path:
    return Path(os.path.expanduser(value)).resolve()


def _apply_env_defaults(settings: Settings) -> Settings:
    if not settings.gemini_api_key:
        settings.gemini_api_key = os.environ.get("GEMINI_API_KEY", "")
    if not settings.turso_url:
        settings.turso_url = os.environ.get("YTS_TURSO_URL", "") or os.environ.get(
            "TURSO_DATABASE_URL", ""
        )
    if not settings.turso_auth_token:
        settings.turso_auth_token = settings.resolved_turso_auth_token()
    return settings


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="YTS_", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8742
    run_mode: RunMode = "api"
    database_path: Path = Field(default_factory=lambda: _expand_path("~/.ytsummariser/data.db"))
    turso_url: str = ""
    turso_auth_token: str = ""
    turso_remote_only: bool = False
    turso_sync_interval: int | None = None

    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    gemini_chat_model: str = "gemini-3.1-flash-lite"
    gemini_embedding_model: str = "gemini-embedding-001"

    summarizer_base_url: str = ""
    summarizer_model: str = ""
    summarizer_api_key: str = ""
    summarizer_max_retries: int = 2
    summarizer_timeout_sec: float = 120.0
    summarizer_system_prompt: str | None = None
    summarizer_user_template: str | None = None
    summarizer_retry_suffix: str | None = None
    summarizer_max_chars_per_chunk: int = 50_000
    summarizer_map_reduce_threshold_chars: int = 300_000

    max_duration_sec: int = 5400
    job_lease_ttl_sec: int = 1800
    job_poll_interval_sec: int = 2
    job_concurrency: int = 2
    channel_poll_interval_min: int = 120
    channel_reconcile_interval_hours: int = 24
    digest_interval_hours: int = 6
    embedding_model: str = ""
    embeddings_enabled: bool = True
    chroma_path: Path = Field(default_factory=lambda: _expand_path("~/.ytsummariser/chroma"))
    chroma_host: str = "127.0.0.1"
    chroma_port: int = 8000
    obsidian_export_dir: Path | None = None
    ssl_verify: bool = True
    ca_bundle_path: Path | None = None

    def resolved_api_key(self) -> str:
        return (
            self.summarizer_api_key
            or self.gemini_api_key
            or os.environ.get("GEMINI_API_KEY", "")
        )

    def resolved_base_url(self) -> str:
        return self.summarizer_base_url or self.gemini_base_url

    def resolved_chat_model(self) -> str:
        return self.summarizer_model or self.gemini_chat_model

    def resolved_embedding_model(self) -> str:
        return self.embedding_model or self.gemini_embedding_model

    def resolved_turso_auth_token(self) -> str:
        return (
            self.turso_auth_token
            or os.environ.get("YTS_TURSO_AUTH_TOKEN", "")
            or os.environ.get("TURSO_AUTH_TOKEN", "")
        )

    @classmethod
    def from_yaml(cls, path: Path | None = None) -> Settings:
        config_path = path or Path(os.environ.get("YTS_CONFIG", "config.yaml"))
        if not config_path.exists():
            return _apply_env_defaults(cls())
        raw: dict[str, Any] = yaml.safe_load(config_path.read_text()) or {}
        flat: dict[str, Any] = {}
        if server := raw.get("server"):
            flat["host"] = server.get("host", "127.0.0.1")
            flat["port"] = server.get("port", 8742)
            if mode := server.get("run_mode"):
                flat["run_mode"] = str(mode)
        if db := raw.get("database"):
            if p := db.get("path"):
                flat["database_path"] = _expand_path(p)
            if turso := db.get("turso"):
                if url := turso.get("url"):
                    flat["turso_url"] = str(url)
                if token := turso.get("auth_token"):
                    flat["turso_auth_token"] = str(token)
                if "remote_only" in turso:
                    flat["turso_remote_only"] = bool(turso["remote_only"])
                if interval := turso.get("sync_interval"):
                    flat["turso_sync_interval"] = int(interval)
        if ssl := raw.get("ssl"):
            if "verify" in ssl:
                flat["ssl_verify"] = bool(ssl["verify"])
            if p := ssl.get("ca_bundle"):
                flat["ca_bundle_path"] = _expand_path(p)
        if gemini := raw.get("gemini"):
            if key := gemini.get("api_key"):
                flat["gemini_api_key"] = key
            flat["gemini_base_url"] = gemini.get(
                "base_url", "https://generativelanguage.googleapis.com/v1beta/openai/"
            )
            flat["gemini_chat_model"] = gemini.get("chat_model", "gemini-3.1-flash-lite")
            flat["gemini_embedding_model"] = gemini.get("embedding_model", "gemini-embedding-001")
            if "ssl_verify" in gemini:
                flat["ssl_verify"] = bool(gemini["ssl_verify"])
            if p := gemini.get("ca_bundle"):
                flat["ca_bundle_path"] = _expand_path(p)
        if summ := raw.get("summarizer"):
            if base := summ.get("base_url"):
                flat["summarizer_base_url"] = base
            if model := summ.get("model"):
                flat["summarizer_model"] = model
            if key := summ.get("api_key"):
                flat["summarizer_api_key"] = key
            flat["summarizer_max_retries"] = summ.get("max_retries", 2)
            flat["summarizer_timeout_sec"] = summ.get("timeout_sec", 120.0)
            flat["summarizer_max_chars_per_chunk"] = summ.get("max_chars_per_chunk", 50_000)
            flat["summarizer_map_reduce_threshold_chars"] = summ.get(
                "map_reduce_threshold_chars", 300_000
            )
            if prompts := summ.get("prompts"):
                if sp := prompts.get("system"):
                    flat["summarizer_system_prompt"] = str(sp).strip()
                if ut := prompts.get("user_template"):
                    flat["summarizer_user_template"] = str(ut).strip()
                if rs := prompts.get("retry_suffix"):
                    flat["summarizer_retry_suffix"] = str(rs).strip()
        if tr := raw.get("transcript"):
            flat["max_duration_sec"] = tr.get("max_duration_sec", 5400)
        if jobs := raw.get("jobs"):
            flat["job_lease_ttl_sec"] = jobs.get("lease_ttl_sec", 1800)
            flat["job_poll_interval_sec"] = jobs.get("poll_interval_sec", 2)
            flat["job_concurrency"] = jobs.get("concurrency", jobs.get("max_concurrent_jobs", 2))
        if ch := raw.get("channels"):
            flat["channel_poll_interval_min"] = ch.get("poll_interval_min", 120)
            flat["channel_reconcile_interval_hours"] = ch.get("reconcile_interval_hours", 24)
        if notif := raw.get("notifications"):
            flat["digest_interval_hours"] = notif.get("digest_interval_hours", 6)
        if emb := raw.get("embeddings"):
            if model := emb.get("model"):
                flat["embedding_model"] = model
            if "enabled" in emb:
                flat["embeddings_enabled"] = bool(emb["enabled"])
        if chroma := raw.get("chromadb"):
            if p := chroma.get("path"):
                flat["chroma_path"] = _expand_path(p)
            flat["chroma_host"] = chroma.get("host", "127.0.0.1")
            flat["chroma_port"] = chroma.get("port", 8000)
        if exp := raw.get("export"):
            if p := exp.get("obsidian_dir"):
                flat["obsidian_export_dir"] = _expand_path(p)
        return _apply_env_defaults(cls(**flat))


def get_settings() -> Settings:
    return Settings.from_yaml()
