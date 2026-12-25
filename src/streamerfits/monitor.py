"""Detección de directos, captura de miniaturas, deduplicación y purga."""

import hashlib
import io
import logging
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from .config import Config, StreamerConfig
from .db import ensure_channel, to_db
from .kick import KickAuthError, KickClient, KickError, Livestream

log = logging.getLogger(__name__)

MAX_BACKOFF_SECONDS = 900
MAX_SLEEP_SECONDS = 60  # la purga y la ventana se revisan al menos una vez por minuto
HASH_SIZE = 16
EXTENSIONS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


def dhash(image: Image.Image) -> str:
    """Hash perceptual de 256 bits: compara cada píxel con su vecino derecho."""
    small = image.convert("L").resize((HASH_SIZE + 1, HASH_SIZE), Image.Resampling.LANCZOS)
    pixels = small.tobytes()
    bits = 0
    for row in range(HASH_SIZE):
        start = row * (HASH_SIZE + 1)
        for col in range(HASH_SIZE):
            bits = bits << 1 | (pixels[start + col] > pixels[start + col + 1])
    return f"{bits:064x}"


def hash_distance(a: str, b: str) -> int:
    return (int(a, 16) ^ int(b, 16)).bit_count()


def purge(conn: sqlite3.Connection, config: Config, now: datetime) -> int:
    """Borra las imágenes vencidas; conserva metadatos, hashes y análisis."""
    cutoff = now - timedelta(hours=config.monitor.retention_hours)
    deleted = 0
    rows = conn.execute(
        "SELECT id, path FROM captures WHERE path IS NOT NULL AND deleted_at IS NULL AND captured_at <= ?",
        (to_db(cutoff),),
    ).fetchall()
    for row in rows:
        if _unlink(config.data_dir / row["path"]):
            with conn:
                conn.execute("UPDATE captures SET deleted_at = ? WHERE id = ?", (to_db(now), row["id"]))
            deleted += 1
    # Archivos sin fila, por ejemplo tras un corte entre escribir y registrar.
    if config.captures_dir.exists():
        for path in config.captures_dir.iterdir():
            try:
                expired = path.stat().st_mtime <= cutoff.timestamp()
            except FileNotFoundError:  # otro proceso la purgó recién
                continue
            if expired and _unlink(path):
                deleted += 1
    return deleted


def _unlink(path: Path) -> bool:
    try:
        path.unlink(missing_ok=True)
        return True
    except OSError as e:  # en Windows, archivo abierto por otro programa
        log.error("No se pudo borrar %s, se reintentará: %s", path, e)
        return False


class ChannelMonitor:
    """Estado de un canal. `tick` se puede llamar en cualquier momento."""

    def __init__(self, conn: sqlite3.Connection, kick: KickClient, config: Config, streamer: StreamerConfig):
        self.conn, self.kick, self.config, self.streamer = conn, kick, config, streamer
        self.channel_id = ensure_channel(conn, streamer)
        row = conn.execute("SELECT external_id FROM channels WHERE id = ?", (self.channel_id,)).fetchone()
        self.user_id = int(row["external_id"]) if row["external_id"] else None
        # Un directo abierto sobrevive a un reinicio del proceso.
        row = conn.execute(
            "SELECT id FROM streams WHERE channel_id = ? AND ended_at IS NULL ORDER BY id DESC", (self.channel_id,)
        ).fetchone()
        self.stream_id: int | None = row["id"] if row else None
        self.live: Livestream | None = None  # None hasta que una consulta lo confirme
        self.next_poll = datetime.min.replace(tzinfo=UTC)
        self.next_capture = datetime.min.replace(tzinfo=UTC)
        self.offline_since: datetime | None = None
        self.offline_count = 0
        self.failures = 0

    def tick(self, now: datetime) -> None:
        # Fuera de la ventana solo se sigue un directo que ya estaba abierto.
        if self.stream_id is None and not self.config.monitor.in_window(now):
            return
        if now >= self.next_poll:
            self._poll(now)
        if self.live and now >= self.next_capture:
            self.next_capture = now + timedelta(seconds=self.config.monitor.capture_seconds)
            self._capture(now)

    def next_due(self) -> datetime:
        return min(self.next_poll, self.next_capture) if self.live else self.next_poll

    def _poll(self, now: datetime) -> None:
        interval = self.config.monitor.poll_seconds
        try:
            if self.user_id is None:
                self.user_id = self.kick.get_user_id(self.streamer.slug)
                with self.conn:
                    self.conn.execute(
                        "UPDATE channels SET external_id = ? WHERE id = ?", (str(self.user_id), self.channel_id)
                    )
            live = self.kick.get_livestream(self.user_id)
        except KickAuthError:
            raise
        except KickError as e:
            # Un error no dice nada sobre el directo: no cuenta como offline.
            self.failures += 1
            wait = max(min(interval * 2 ** (self.failures - 1), MAX_BACKOFF_SECONDS), e.retry_after or 0)
            self.next_poll = now + timedelta(seconds=wait)
            log.warning("%s: %s; reintento en %.0f s", self.streamer.slug, e, wait)
            return
        self.failures = 0
        self.next_poll = now + timedelta(seconds=interval)
        if live:
            self._on_live(live, now)
        else:
            self._on_offline(now)

    def _on_live(self, live: Livestream, now: datetime) -> None:
        self.offline_count, self.offline_since = 0, None
        self.live = live
        with self.conn:
            stream_id = self.conn.execute(
                """INSERT INTO streams (channel_id, external_id, title, category, started_at, detected_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT (channel_id, external_id) DO UPDATE
                   SET title = excluded.title, category = excluded.category, ended_at = NULL
                   RETURNING id""",
                (self.channel_id, live.id, live.title, live.category, to_db(live.started_at), to_db(now)),
            ).fetchone()["id"]
            # Empezó otro directo sin que se observara el corte entre ambos.
            self.conn.execute(
                "UPDATE streams SET ended_at = ? WHERE channel_id = ? AND id <> ? AND ended_at IS NULL",
                (to_db(now), self.channel_id, stream_id),
            )
        if stream_id != self.stream_id:
            log.info("%s está en vivo: %s", self.streamer.name, live.title)
        self.stream_id = stream_id

    def _on_offline(self, now: datetime) -> None:
        self.live = None
        if self.stream_id is None:
            return
        self.offline_count += 1
        self.offline_since = self.offline_since or now
        if self.offline_count < self.config.monitor.offline_polls_to_close:
            return
        with self.conn:
            self.conn.execute(
                "UPDATE streams SET ended_at = ? WHERE id = ?", (to_db(self.offline_since), self.stream_id)
            )
        log.info("%s terminó el directo", self.streamer.name)
        self.stream_id, self.offline_count, self.offline_since = None, 0, None

    def _capture(self, now: datetime) -> None:
        if not self.live.thumbnail:
            log.warning("%s: el directo no tiene miniatura", self.streamer.slug)
            return
        try:
            content = self.kick.download_thumbnail(self.live.thumbnail).content
            with Image.open(io.BytesIO(content)) as image:
                image.load()
                extension = EXTENSIONS[image.format]
                width, height = image.size
                perceptual = dhash(image)
        except KickError as e:
            log.warning("%s: %s", self.streamer.slug, e)
            return
        except (UnidentifiedImageError, OSError, KeyError, Image.DecompressionBombError) as e:
            log.warning("%s: la miniatura no es una imagen válida: %r", self.streamer.slug, e)
            return

        digest = hashlib.sha256(content).hexdigest()
        duplicate_of = self._find_duplicate(digest, perceptual)
        path = None
        if duplicate_of is None:
            path = f"captures/{self.stream_id}-{now.astimezone(UTC):%Y%m%dT%H%M%SZ}.{extension}"
            self.config.captures_dir.mkdir(parents=True, exist_ok=True)
            (self.config.data_dir / path).write_bytes(content)
        with self.conn:
            self.conn.execute(
                """INSERT INTO captures
                   (stream_id, captured_at, sha256, dhash, width, height, duplicate_of, path)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (self.stream_id, to_db(now), digest, perceptual, width, height, duplicate_of, path),
            )
        log.info("Captura %dx%d %s", width, height, f"repetida (#{duplicate_of})" if duplicate_of else path)

    def _find_duplicate(self, digest: str, perceptual: str) -> int | None:
        rows = self.conn.execute(
            "SELECT id, sha256, dhash FROM captures WHERE stream_id = ? AND duplicate_of IS NULL ORDER BY id DESC",
            (self.stream_id,),
        ).fetchall()
        for row in rows:
            if row["sha256"] == digest:
                return row["id"]
        # El parecido se mide solo contra la última imagen guardada.
        if rows and hash_distance(rows[0]["dhash"], perceptual) <= self.config.monitor.dhash_max_distance:
            return rows[0]["id"]
        return None


def run(conn: sqlite3.Connection, kick: KickClient, config: Config) -> None:
    purge(conn, config, datetime.now(UTC))  # antes que nada: la PC pudo estar apagada
    monitors = [ChannelMonitor(conn, kick, config, s) for s in config.streamers]
    m = config.monitor
    log.info("Monitoreando %s de %s a %s (%s)", ", ".join(s.slug for s in config.streamers),
             f"{m.window_start:%H:%M}", f"{m.window_end:%H:%M}", m.timezone)
    while True:
        purge(conn, config, datetime.now(UTC))
        for monitor in monitors:
            monitor.tick(datetime.now(UTC))
        wait = (min(monitor.next_due() for monitor in monitors) - datetime.now(UTC)).total_seconds()
        # Fuera de la ventana next_due queda en el pasado: se espera el máximo.
        time.sleep(min(wait, MAX_SLEEP_SECONDS) if wait > 0 else _idle_sleep(monitors, config))


def _idle_sleep(monitors: list[ChannelMonitor], config: Config) -> float:
    active = config.monitor.in_window(datetime.now(UTC)) or any(m.stream_id for m in monitors)
    return 1 if active else MAX_SLEEP_SECONDS
