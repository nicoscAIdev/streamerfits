from datetime import datetime, timedelta

import pytest
from conftest import NOW, live

from streamerfits import monitor


def test_run_loop_captures_then_idles_outside_window(monkeypatch, conn, kick, config):
    """Reloj simulado: directo de 20 min y salida de la ventana, sin bucle activo."""
    clock = [NOW]
    sleeps = []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    def sleep(seconds):
        assert seconds > 0
        sleeps.append(seconds)
        clock[0] += timedelta(seconds=seconds)
        if clock[0] > NOW + timedelta(minutes=20):
            kick.stream = None
        if clock[0] > NOW + timedelta(hours=7):
            raise KeyboardInterrupt

    monkeypatch.setattr(monitor, "datetime", Clock)
    monkeypatch.setattr(monitor.time, "sleep", sleep)
    kick.stream = live()
    with pytest.raises(KeyboardInterrupt):
        monitor.run(conn, kick, config)
    assert conn.execute("SELECT count(*) FROM captures").fetchone()[0] == 5  # 0, 5, 10, 15 y 20 min
    assert conn.execute("SELECT ended_at FROM streams").fetchone()[0]
    assert kick.polls == 150  # 5 h de ventana cada 2 min
    assert sleeps[-1] == 60 and len(sleeps) < 500
