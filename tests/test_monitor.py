import os
from datetime import timedelta

import pytest
from conftest import NOW, live, make_image

from streamerfits.kick import KickAuthError, KickError
from streamerfits.monitor import ChannelMonitor, purge


@pytest.fixture
def monitor(conn, kick, config):
    return ChannelMonitor(conn, kick, config, config.streamers[0])


def minutes(n):
    return NOW + timedelta(minutes=n)


def streams(conn):
    return conn.execute("SELECT * FROM streams ORDER BY id").fetchall()


def captures(conn):
    return conn.execute("SELECT * FROM captures ORDER BY id").fetchall()


def test_captures_on_schedule_and_skips_duplicates(monitor, kick, conn, config):
    kick.stream = live()
    monitor.tick(NOW)
    monitor.tick(minutes(2))  # consulta, pero todavía no captura
    assert len(captures(conn)) == 1
    monitor.tick(minutes(5))  # misma imagen
    kick.image = make_image(5)
    monitor.tick(minutes(10))
    rows = captures(conn)
    assert [r["duplicate_of"] for r in rows] == [None, rows[0]["id"], None]
    assert rows[1]["path"] is None
    assert len(list(config.captures_dir.iterdir())) == 2
    assert (config.data_dir / rows[0]["path"]).exists()
    assert (rows[0]["width"], rows[0]["height"]) == (320, 180)


def test_restart_keeps_the_same_stream(monitor, kick, conn, config):
    kick.stream = live()
    monitor.tick(NOW)
    restarted = ChannelMonitor(conn, kick, config, config.streamers[0])
    restarted.tick(minutes(1))
    assert len(streams(conn)) == 1
    assert streams(conn)[0]["ended_at"] is None


def test_closes_after_two_offline_polls_but_not_on_errors(monitor, kick, conn):
    kick.stream = live()
    monitor.tick(NOW)
    kick.stream = KickError("sin red")
    for n in (2, 4, 8, 16, 32):
        monitor.tick(minutes(n))
    assert streams(conn)[0]["ended_at"] is None
    kick.stream = None
    monitor.tick(minutes(60))
    assert streams(conn)[0]["ended_at"] is None
    monitor.tick(minutes(62))
    assert streams(conn)[0]["ended_at"] == "2026-12-26T02:00:00+00:00"  # primera vez offline


def test_new_stream_closes_previous_one(monitor, kick, conn):
    kick.stream = live("s1")
    monitor.tick(NOW)
    kick.stream = live("s2")
    monitor.tick(minutes(2))
    first, second = streams(conn)
    assert first["ended_at"] and second["ended_at"] is None


def test_window_ignored_only_while_a_stream_is_open(monitor, kick, conn):
    after_window = NOW + timedelta(hours=6)  # 04:00
    monitor.tick(after_window)
    assert kick.polls == 0
    kick.stream = live()
    monitor.tick(NOW)
    monitor.tick(after_window)
    assert kick.polls == 2
    kick.stream = None
    monitor.tick(after_window + timedelta(minutes=2))
    monitor.tick(after_window + timedelta(minutes=4))
    monitor.tick(after_window + timedelta(minutes=6))
    assert kick.polls == 4
    assert streams(conn)[0]["ended_at"]


def test_backoff_grows_and_honours_retry_after(monitor, kick):
    kick.stream = KickError("500")
    monitor.tick(NOW)
    assert monitor.next_due() == minutes(2)
    monitor.tick(minutes(2))
    assert monitor.next_due() == minutes(6)
    kick.stream = KickError("429", retry_after=3600)
    monitor.tick(minutes(6))
    assert monitor.next_due() == minutes(66)


def test_auth_error_stops(monitor, kick):
    kick.stream = KickAuthError("no")
    with pytest.raises(KickAuthError):
        monitor.tick(NOW)


@pytest.mark.parametrize("image", [b"no es imagen", make_image(1)[:500], KickError("403")])
def test_bad_thumbnail_is_skipped(monitor, kick, conn, image):
    kick.stream, kick.image = live(), image
    monitor.tick(NOW)
    assert captures(conn) == [] and len(streams(conn)) == 1


def test_purge_removes_expired_and_orphan_files(monitor, kick, conn, config):
    kick.stream = live()
    monitor.tick(NOW)
    path = config.data_dir / captures(conn)[0]["path"]
    os.utime(path, (NOW.timestamp(),) * 2)
    assert purge(conn, config, NOW + timedelta(hours=22, minutes=59)) == 0
    orphan = config.captures_dir / "huerfana.jpg"
    orphan.write_bytes(b"x")
    os.utime(orphan, (NOW.timestamp(),) * 2)
    assert purge(conn, config, NOW + timedelta(hours=23)) == 2
    assert not path.exists() and not orphan.exists()
    row = captures(conn)[0]
    assert row["deleted_at"] and row["sha256"]
