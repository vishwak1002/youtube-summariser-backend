from __future__ import annotations

from pathlib import Path

from ytsummariser.config import Settings


def test_settings_loads_gemini_from_yaml(tmp_path: Path):
    config = tmp_path / "config.yaml"
    config.write_text(
        """
gemini:
  base_url: "https://generativelanguage.googleapis.com/v1beta/openai/"
  chat_model: "gemini-2.5-flash"
  embedding_model: "gemini-embedding-001"
  api_key: "yaml-key"
summarizer:
  max_chars_per_chunk: 40000
  map_reduce_threshold_chars: 150000
"""
    )
    settings = Settings.from_yaml(config)
    assert settings.gemini_api_key == "yaml-key"
    assert settings.gemini_base_url == "https://generativelanguage.googleapis.com/v1beta/openai/"
    assert settings.gemini_chat_model == "gemini-2.5-flash"
    assert settings.gemini_embedding_model == "gemini-embedding-001"
    assert settings.summarizer_max_chars_per_chunk == 40_000
    assert settings.summarizer_map_reduce_threshold_chars == 150_000
    assert settings.resolved_api_key() == "yaml-key"
    assert settings.resolved_chat_model() == "gemini-2.5-flash"
    assert settings.resolved_embedding_model() == "gemini-embedding-001"


def test_settings_gemini_api_key_env_fallback(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    config = tmp_path / "missing.yaml"
    settings = Settings.from_yaml(config)
    assert settings.gemini_api_key == ""

    monkeypatch.setenv("GEMINI_API_KEY", "env-key")
    settings = Settings.from_yaml(config)
    assert settings.gemini_api_key == "env-key"
    assert settings.resolved_api_key() == "env-key"


def test_summarizer_overrides_take_precedence(tmp_path: Path):
    config = tmp_path / "config.yaml"
    config.write_text(
        """
gemini:
  chat_model: "gemini-2.5-flash"
  api_key: "gemini-key"
summarizer:
  model: "custom-model"
  api_key: "summarizer-key"
"""
    )
    settings = Settings.from_yaml(config)
    assert settings.resolved_api_key() == "summarizer-key"
    assert settings.resolved_chat_model() == "custom-model"
