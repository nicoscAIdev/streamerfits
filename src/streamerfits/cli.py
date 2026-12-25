import argparse
import io
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image

from . import db, monitor, vision
from .config import Config, ConfigError, load_config, load_credentials
from .kick import KickClient, KickError
from .report import build_report


def check(config: Config, kick: KickClient) -> None:
    for streamer in config.streamers:
        user_id = kick.get_user_id(streamer.slug)
        live = kick.get_livestream(user_id)
        print(f"{streamer.name} (kick.com/{streamer.slug}, id {user_id}): {'EN VIVO' if live else 'offline'}")
        if not live:
            continue
        print(f"  Título: {live.title}\n  Categoría: {live.category}\n  Inicio (UTC): {live.started_at}")
        print(f"  Miniatura: {live.thumbnail}")
        if live.thumbnail:
            thumbnail = kick.download_thumbnail(live.thumbnail)  # solo en memoria
            with Image.open(io.BytesIO(thumbnail.content)) as image:
                print(f"  Imagen: {image.format} {image.width}x{image.height}, {len(thumbnail.content) // 1024} KB")
            for name in ("cache-control", "age", "last-modified", "etag", "date"):
                if name in thumbnail.headers:
                    print(f"  {name}: {thumbnail.headers[name]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="streamerfits")
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="consulta el estado del canal y la miniatura, sin guardar nada")
    commands.add_parser("monitor", help="detecta directos y captura miniaturas (Ctrl+C para salir)")
    analyze = commands.add_parser("analyze", help="analiza las capturas pendientes con el modelo local")
    analyze.add_argument("--limit", type=int, help="cantidad máxima de capturas")
    report = commands.add_parser("report", help="resume capturas y análisis")
    report.add_argument("--detail", action="store_true", help="lista cada captura, para la revisión manual")
    commands.add_parser("purge", help="borra las imágenes vencidas")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):  # títulos con emojis en consolas de Windows
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    try:
        config = load_config(args.config)
        if args.command in ("check", "monitor"):
            kick = KickClient(*load_credentials(args.config.parent / ".env"))
        if args.command == "check":
            check(config, kick)
            return 0
        conn = db.connect(config.db_path)
        if args.command == "monitor":
            monitor.run(conn, kick, config)
            return 0
        purged = monitor.purge(conn, config, datetime.now(UTC))
        if args.command == "purge":
            print(f"Imágenes borradas: {purged}")
        elif args.command == "analyze":
            ok, errors = vision.analyze_pending(conn, vision.make_client(config.vision), config, args.limit)
            print(f"Analizadas: {ok} ok, {errors} con error")
        elif args.command == "report":
            print(build_report(conn, config, args.detail))
        return 0
    except KeyboardInterrupt:
        return 0
    except (ConfigError, KickError, vision.VisionUnavailable) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
