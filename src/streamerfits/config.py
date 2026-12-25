"""Configuración (config.toml) y credenciales (.env o variables de entorno)."""

import os
import tomllib
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class MonitorConfig:
    timezone: ZoneInfo
    window_start: time
    window_end: time
    poll_seconds: int
    capture_seconds: int
    offline_polls_to_close: int
    dhash_max_distance: int
    retention_hours: float

    def in_window(self, now: datetime) -> bool:
        """`now` debe tener zona horaria. El fin de la ventana es exclusivo."""
        local = now.astimezone(self.timezone).time()
        if self.window_start <= self.window_end:
            return self.window_start <= local < self.window_end
        return local >= self.window_start or local < self.window_end


@dataclass(frozen=True)
class VisionConfig:
    host: str
    model: str
    timeout_seconds: float


@dataclass(frozen=True)
class StreamerConfig:
    name: str
    country_code: str
    country_name: str
    platform: str
    slug: str


@dataclass(frozen=True)
class Config:
    data_dir: Path
    monitor: MonitorConfig
    vision: VisionConfig
    streamers: tuple[StreamerConfig, ...]

    @property
    def db_path(self) -> Path:
        return self.data_dir / "streamerfits.db"

    @property
    def captures_dir(self) -> Path:
        return self.data_dir / "captures"


def load_config(path: Path) -> Config:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
        mon = dict(raw["monitor"])
        monitor = MonitorConfig(
            timezone=ZoneInfo(mon.pop("timezone")),
            window_start=time.fromisoformat(mon.pop("window_start")),
            window_end=time.fromisoformat(mon.pop("window_end")),
            **mon,
        )
        config = Config(
            data_dir=(path.parent / raw["data_dir"]).resolve(),
            monitor=monitor,
            vision=VisionConfig(**raw["vision"]),
            streamers=tuple(StreamerConfig(**s) for s in raw["streamers"]),
        )
    except FileNotFoundError as e:
        raise ConfigError(f"No existe el archivo de configuración: {path}") from e
    except (KeyError, TypeError, ValueError) as e:  # incluye TOMLDecodeError y zona inválida
        raise ConfigError(f"{path} es inválido: {e!r}") from e
    _validate(config)
    return config


def _validate(config: Config) -> None:
    m, v = config.monitor, config.vision
    if m.poll_seconds < 30 or m.capture_seconds < 60:
        raise ConfigError("poll_seconds debe ser >= 30 y capture_seconds >= 60")
    if m.offline_polls_to_close < 1:
        raise ConfigError("offline_polls_to_close debe ser >= 1")
    if not 0 < m.retention_hours <= 23:
        raise ConfigError("retention_hours debe estar entre 0 y 23 (términos de Kick: 24 h)")
    # Los términos de Kick no permiten compartir el contenido con terceros.
    if urlsplit(v.host).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ConfigError("vision.host debe ser local: las capturas no pueden salir de la PC")
    if v.model.endswith("cloud"):
        raise ConfigError("vision.model no puede ser un modelo cloud de Ollama")
    for s in config.streamers:
        if s.platform != "kick":
            raise ConfigError(f"Plataforma no soportada todavía: {s.platform}")


def load_credentials(env_path: Path) -> tuple[str, str]:
    values: dict[str, str] = {}
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8-sig").splitlines():
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                values[key.strip()] = value.strip().strip("\"'")
    found = [os.environ.get(k) or values.get(k) for k in ("KICK_CLIENT_ID", "KICK_CLIENT_SECRET")]
    if not all(found):
        raise ConfigError(
            "Faltan KICK_CLIENT_ID y KICK_CLIENT_SECRET. Creá una app en "
            "https://dev.kick.com y completá .env (ver .env.example)."
        )
    return found[0], found[1]
