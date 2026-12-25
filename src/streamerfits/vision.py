"""Análisis de prendas con un modelo local de Ollama."""

import logging
import sqlite3
import time
from datetime import UTC, datetime
from typing import Literal

import httpx
import ollama
from pydantic import BaseModel, ValidationError

from .config import Config, VisionConfig
from .db import to_db

log = logging.getLogger(__name__)

# Cambiarla al tocar el prompt o el esquema: las capturas se vuelven a analizar.
PROMPT_VERSION = "1"

PROMPT = """\
La imagen es una captura de una transmisión en vivo. Puede mostrar al streamer en \
una cámara chica, un videojuego, un video u otras personas.

Describí solo la ropa que usa el streamer, es decir, la persona de la cámara de la \
transmisión. Ignorá personajes de videojuegos y personas dentro de otros videos.

- streamer_visible: si se ve al streamer.
- prendas: una entrada por prenda visible. Lista vacía si no se distingue ninguna.
- colores: colores en español, el principal primero.
- diseno: estampado, rayas o detalles, o "liso".
- texto_o_logo: texto o logo que se lee en la prenda, o null.
- marca: solo si se deduce de un texto o logo visible en la prenda. Si no, null.
- confianza: qué tan clara se ve la prenda.

No adivines. No describas la cara ni ningún rasgo de la persona."""


class Garment(BaseModel):
    tipo: Literal[
        "remera", "camiseta_deportiva", "camisa", "buzo", "campera", "sweater", "musculosa",
        "gorra", "gorro", "pantalon", "short", "calzado", "accesorio", "otro",
    ]
    colores: list[str]
    diseno: str
    texto_o_logo: str | None
    marca: str | None
    confianza: Literal["alta", "media", "baja"]


class Analysis(BaseModel):
    streamer_visible: bool
    prendas: list[Garment]


class VisionUnavailable(Exception):
    """Ollama no responde o falta el modelo: no tiene sentido seguir."""


def make_client(config: VisionConfig) -> ollama.Client:
    return ollama.Client(host=config.host, timeout=config.timeout_seconds)


def analyze_image(client: ollama.Client, model: str, image: bytes) -> Analysis:
    response = client.chat(
        model=model,
        messages=[{"role": "user", "content": PROMPT, "images": [image]}],
        format=Analysis.model_json_schema(),
        options={"temperature": 0, "num_ctx": 4096, "num_predict": 1024},
    )
    result = Analysis.model_validate_json(response.message.content or "")
    for garment in result.prendas:
        # Regla del proyecto: sin evidencia visible no hay marca.
        if not (garment.texto_o_logo or "").strip():
            garment.texto_o_logo = garment.marca = None
    return result


def analyze_pending(
    conn: sqlite3.Connection, client: ollama.Client, config: Config, limit: int | None = None
) -> tuple[int, int]:
    """Analiza de a una las capturas sin resultado válido. Devuelve (ok, errores)."""
    model = config.vision.model
    rows = conn.execute(
        """SELECT id, path FROM captures c
           WHERE path IS NOT NULL AND deleted_at IS NULL AND NOT EXISTS (
               SELECT 1 FROM analyses a WHERE a.capture_id = c.id AND a.model = ?
               AND a.prompt_version = ? AND a.result_json IS NOT NULL)
           ORDER BY captured_at LIMIT ?""",
        (model, PROMPT_VERSION, -1 if limit is None else limit),
    ).fetchall()
    ok = errors = 0
    for number, row in enumerate(rows, 1):
        try:
            image = (config.data_dir / row["path"]).read_bytes()
        except FileNotFoundError:  # el monitor la purgó mientras tanto
            continue
        started = time.monotonic()
        result = error = None
        try:
            result = analyze_image(client, model, image).model_dump_json()
        except ValidationError as e:
            error = f"JSON inválido: {e.errors(include_input=False, include_url=False)}"
        except httpx.TimeoutException:
            error = "Tiempo de espera agotado"
        except ollama.ResponseError as e:
            if e.status_code == 404:
                raise VisionUnavailable(f"Falta el modelo. Ejecutá: ollama pull {model}") from e
            error = f"Ollama: {e.error}"
        except (ConnectionError, httpx.TransportError) as e:
            raise VisionUnavailable(f"No se pudo conectar con Ollama en {config.vision.host}") from e
        duration = time.monotonic() - started
        with conn:
            conn.execute(
                """INSERT INTO analyses
                   (capture_id, model, prompt_version, analyzed_at, duration_seconds, result_json, error)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (row["id"], model, PROMPT_VERSION, to_db(datetime.now(UTC)), duration, result, error),
            )
        ok, errors = ok + (error is None), errors + (error is not None)
        log.info("[%d/%d] captura #%d: %s (%.0f s)", number, len(rows), row["id"], error or "ok", duration)
    return ok, errors
