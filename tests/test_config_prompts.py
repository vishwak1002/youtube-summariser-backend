from __future__ import annotations

from pathlib import Path

from ytsummariser.config import Settings


def test_settings_loads_summarizer_prompts_from_yaml(tmp_path: Path):
    config = tmp_path / "config.yaml"
    config.write_text(
        """
summarizer:
  prompts:
    system: |
      Custom system
    user_template: |
      Video: {title}
      Channel: {channel_name}
      Transcript: {transcript}
    retry_suffix: |
      Retry now
"""
    )
    settings = Settings.from_yaml(config)
    assert settings.summarizer_system_prompt == "Custom system"
    assert settings.summarizer_user_template == (
        "Video: {title}\nChannel: {channel_name}\nTranscript: {transcript}"
    )
    assert settings.summarizer_retry_suffix == "Retry now"
