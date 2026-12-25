import json
from types import SimpleNamespace

import ollama
import pytest
from conftest import NOW, live, make_image

from streamerfits.monitor import ChannelMonitor
from streamerfits.report import build_report
from streamerfits.vision import VisionUnavailable, analyze_pending


def garment(**changes):
    return {"tipo": "remera", "colores": ["negro"], "diseno": "liso", "texto_o_logo": None,
            "marca": None, "confianza": "media"} | changes


class FakeOllama:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.reply, Exception):
            raise self.reply
        return SimpleNamespace(message=SimpleNamespace(content=self.reply))


@pytest.fixture
def captured(conn, kick, config):
    kick.stream = live()
    ChannelMonitor(conn, kick, config, config.streamers[0]).tick(NOW)


def test_brand_requires_visible_evidence(conn, config, captured):
    reply = json.dumps({"streamer_visible": True, "prendas": [
        garment(marca="Nike"), garment(marca="Adidas", texto_o_logo="tres tiras")]})
    client = FakeOllama(reply)
    assert analyze_pending(conn, client, config) == (1, 0)
    stored = json.loads(conn.execute("SELECT result_json FROM analyses").fetchone()[0])
    assert [g["marca"] for g in stored["prendas"]] == [None, "Adidas"]
    assert client.calls[0]["messages"][0]["images"] == [make_image(1)]
    assert analyze_pending(conn, client, config) == (0, 0)  # no repite lo ya analizado
    report = build_report(conn, config, detail=True)
    assert "1 ok, 0 con error" in report and "marca Adidas" in report and "320x180" in report


@pytest.mark.parametrize("reply", ["", '{"streamer_visible": tr', '{"streamer_visible": true, "prendas": [{}]}'])
def test_invalid_json_is_recorded_and_retried(conn, config, captured, reply):
    assert analyze_pending(conn, FakeOllama(reply), config) == (0, 1)
    assert "JSON inválido" in conn.execute("SELECT error FROM analyses").fetchone()[0]
    good = FakeOllama('{"streamer_visible": false, "prendas": []}')
    assert analyze_pending(conn, good, config) == (1, 0)
    assert "1 ok, 0 con error" in build_report(conn, config)


@pytest.mark.parametrize("error", [ConnectionError(), ollama.ResponseError("not found", 404)])
def test_unavailable_model_aborts_without_recording(conn, config, captured, error):
    with pytest.raises(VisionUnavailable):
        analyze_pending(conn, FakeOllama(error), config)
    assert conn.execute("SELECT count(*) FROM analyses").fetchone()[0] == 0


def test_empty_report(conn, config):
    assert "ningún directo" in build_report(conn, config)
