"""Métricas para decidir si las miniaturas y el modelo alcanzan."""

import sqlite3
from datetime import datetime
from statistics import median

from .config import Config
from .vision import PROMPT_VERSION, Analysis


def build_report(conn: sqlite3.Connection, config: Config, detail: bool = False) -> str:
    lines: list[str] = []
    streams = conn.execute(
        """SELECT s.*, st.name FROM streams s JOIN channels c ON c.id = s.channel_id
           JOIN streamers st ON st.id = c.streamer_id ORDER BY s.detected_at"""
    ).fetchall()
    for stream in streams:
        captures = conn.execute(
            "SELECT * FROM captures WHERE stream_id = ? ORDER BY captured_at", (stream["id"],)
        ).fetchall()
        unique = [c for c in captures if c["duplicate_of"] is None]
        times = [datetime.fromisoformat(c["captured_at"]) for c in unique]
        gaps = [(b - a).total_seconds() / 60 for a, b in zip(times, times[1:])]
        sizes = sorted({f"{c['width']}x{c['height']}" for c in unique})
        lines += [
            f"{stream['name']}: {stream['title']}",
            f"  Detectado {stream['detected_at']} | fin {stream['ended_at'] or 'en curso'}",
            f"  Capturas: {len(captures)} ({len(unique)} distintas, {len(captures) - len(unique)} repetidas)",
            f"  Resolución: {', '.join(sizes) or '-'}",
            f"  Mediana entre imágenes distintas: {f'{median(gaps):.1f} min' if gaps else '-'}",
        ]
        lines += _analysis_lines(conn, config, unique, detail)
        lines.append("")
    if not lines:
        return "Todavía no se registró ningún directo."
    lines.append("Las prendas son estimaciones del modelo, sin confirmar.")
    return "\n".join(lines)


def _analysis_lines(conn: sqlite3.Connection, config: Config, captures: list, detail: bool) -> list[str]:
    done, durations, errors, detail_lines = [], [], 0, []
    for capture in captures:
        # El último intento de cada captura con el modelo y el prompt actuales.
        row = conn.execute(
            """SELECT * FROM analyses WHERE capture_id = ? AND model = ? AND prompt_version = ?
               ORDER BY id DESC LIMIT 1""",
            (capture["id"], config.vision.model, PROMPT_VERSION),
        ).fetchone()
        summary = "sin analizar"
        if row:
            durations.append(row["duration_seconds"])
            if row["error"]:
                errors += 1
                summary = row["error"]
            else:
                analysis = Analysis.model_validate_json(row["result_json"])
                done.append(analysis)
                summary = "; ".join(
                    f"{g.tipo} {'/'.join(g.colores)}, marca {g.marca or '?'} (confianza {g.confianza})"
                    for g in analysis.prendas
                ) or "sin prendas"
        location = "(imagen borrada)" if capture["deleted_at"] else config.data_dir / capture["path"]
        detail_lines.append(f"    #{capture['id']} {location}\n      {summary}")
    lines = [f"  Análisis: {len(done)} ok, {errors} con error, {len(captures) - len(done) - errors} pendientes"]
    if done:
        with_clothes = sum(bool(a.prendas) for a in done)
        lines.append(f"  Con ropa detectada: {with_clothes}/{len(done)} ({with_clothes / len(done):.0%})")
    if durations:
        lines.append(f"  Mediana de análisis: {median(durations):.0f} s")
    return lines + (detail_lines if detail else [])
