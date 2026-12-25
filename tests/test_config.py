from datetime import datetime

import pytest

from streamerfits.config import ConfigError, load_config, load_credentials


@pytest.mark.parametrize(
    "clock, expected",
    [("17:59", False), ("18:00", True), ("23:59", True), ("00:00", True), ("02:59", True), ("03:00", False)],
)
def test_window_crosses_midnight(config, clock, expected):
    now = datetime.fromisoformat(f"2026-12-25T{clock}:00-03:00")
    assert config.monitor.in_window(now) is expected


@pytest.mark.parametrize(
    "old, new",
    [
        ("retention_hours = 23", "retention_hours = 48"),
        ("http://127.0.0.1:11434", "https://ollama.com"),
        ("qwen3-vl:2b-instruct", "qwen3-vl:235b-cloud"),
        ("poll_seconds = 120", "poll_seconds = 1"),
        ('timezone = "America/Argentina/Buenos_Aires"', 'timezone = "Nada/Nada"'),
        ("poll_seconds", "typo_seconds"),
    ],
)
def test_rejects_unsafe_or_invalid_config(config, old, new):
    path = config.data_dir.parent / "config.toml"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_credentials(tmp_path, monkeypatch):
    monkeypatch.delenv("KICK_CLIENT_ID", raising=False)
    monkeypatch.delenv("KICK_CLIENT_SECRET", raising=False)
    env = tmp_path / ".env"
    with pytest.raises(ConfigError):
        load_credentials(env)
    env.write_text('# nota\nKICK_CLIENT_ID=abc\nKICK_CLIENT_SECRET="x=y"\n', encoding="utf-8")
    assert load_credentials(env) == ("abc", "x=y")
