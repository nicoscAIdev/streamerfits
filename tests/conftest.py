import io
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import Image

from streamerfits import db
from streamerfits.config import load_config
from streamerfits.kick import KickError, Livestream, Thumbnail

ROOT = Path(__file__).parent.parent
NOW = datetime(2026, 12, 26, 1, 0, tzinfo=UTC)  # 22:00 en Argentina, dentro de la ventana


def make_image(seed: int) -> bytes:
    noise = Image.frombytes("L", (8, 8), bytes((i * seed * 37 + i * i * seed) % 256 for i in range(64)))
    out = io.BytesIO()
    noise.resize((320, 180)).convert("RGB").save(out, "JPEG")
    return out.getvalue()


def live(id="s1", thumbnail="https://img.example/t.jpeg"):
    return Livestream(id, "Título", "Just Chatting", NOW, thumbnail)


class FakeKick:
    """Cada atributo es el próximo resultado; una excepción se lanza."""

    def __init__(self):
        self.stream = None
        self.image = make_image(1)
        self.polls = 0

    def get_user_id(self, slug):
        return 42

    def get_livestream(self, user_id):
        assert user_id == 42
        self.polls += 1
        if isinstance(self.stream, Exception):
            raise self.stream
        return self.stream

    def download_thumbnail(self, url):
        if isinstance(self.image, KickError):
            raise self.image
        return Thumbnail(self.image, {})


@pytest.fixture
def config(tmp_path):
    (tmp_path / "config.toml").write_text((ROOT / "config.toml").read_text(encoding="utf-8"), encoding="utf-8")
    return load_config(tmp_path / "config.toml")


@pytest.fixture
def conn(config):
    conn = db.connect(config.db_path)
    yield conn
    conn.close()


@pytest.fixture
def kick():
    return FakeKick()
