import json
import time
from types import SimpleNamespace

import pytest

from backend import lighter_btc_journal as journal
from backend import lighter_btc_scalp as scalp


@pytest.fixture
def tape(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "MAX_BYTES", 20)
    monkeypatch.setattr(journal.shutil, "disk_usage", lambda _: SimpleNamespace(free=10**9))
    return tmp_path / "events.jsonl"


def ordered_events(path):
    records = []
    for slot in range(journal.BACKUPS, -1, -1):
        file = path.with_name(path.name + "." + str(slot)) if slot else path
        if file.exists():
            data = file.read_bytes()
            assert len(data) <= journal.MAX_BYTES
            assert not data or data.endswith(b"\n")
            records.extend(json.loads(line) for line in data.splitlines())
    return records


def test_rotation_through_restarts_and_partial_tail(tape):
    expected = [{"n": i} for i in range(14)]
    for i in range(0, 14, 2):
        log = journal.BtcEventJournal(tape)
        for event in expected[i:i+2]:
            log.write(event)
        log.close()
        assert ordered_events(tape) == expected[max(i-6, 0):i+2]
        with tape.open("ab") as stream:
            stream.write(b'{"n":')
    assert len(list(tape.parent.iterdir())) == 4


def test_import_oversized_prefix_and_partial_record(tape):
    # Two complete records per segment, even when the cap falls inside a line.
    tape.write_bytes(b'bad beginning\n' + b''.join(
        b'{"n":%d}\n' % i for i in range(12)) + b'{"n":12')
    log = journal.BtcEventJournal(tape)
    log.write({"n": 13})
    log.close()
    assert ordered_events(tape) == [{"n": i} for i in [6, 7, 8, 9, 10, 11, 13]]
    assert len(list(tape.parent.iterdir())) == 4


def test_exact_limit_no_split_and_oversized_event_rejected(tape, monkeypatch):
    monkeypatch.setattr(journal, "MAX_BYTES", 16)
    log = journal.BtcEventJournal(tape)
    for i in range(9):
        log.write({"n": i})
    with pytest.raises(ValueError):
        log.write({"n": "x"*30})
    log.close()
    assert log.rotations == 4
    assert ordered_events(tape) == [{"n": i} for i in range(2, 9)]


def test_failed_legacy_copy_does_not_truncate_source(tape, monkeypatch):
    data = b'{"n":1}\n' * 10
    tape.write_bytes(data)
    log = journal.BtcEventJournal(tape)

    def fail(_):
        raise OSError("write failed")

    monkeypatch.setattr(journal.os, "fsync", fail)
    with pytest.raises(OSError):
        log.write({"n": 2})
    assert log.stream is None
    assert tape.read_bytes() == data and list(tape.parent.iterdir()) == [tape]


def test_writer_recovers_from_low_space_without_queue_deadlock(tape, monkeypatch):
    monkeypatch.setattr(journal, "MAX_BYTES", 2048)
    free = SimpleNamespace(free=journal.RESERVE_BYTES-1)
    monkeypatch.setattr(journal.shutil, "disk_usage", lambda _: free)
    clock = SimpleNamespace(value=100.0)
    monkeypatch.setattr(scalp, "time", SimpleNamespace(monotonic=lambda: clock.value, time=time.time))
    runtime = scalp.BtcScalpRuntime(tape.with_suffix(".json"), tape)

    def submit(seq, **payload):
        runtime.record_raw_event("lighter", seq, payload)
        deadline = time.monotonic() + 3
        while runtime._queue.unfinished_tasks and time.monotonic() < deadline:
            time.sleep(0.01)
        assert runtime._queue.unfinished_tasks == 0
        return runtime.status()["recorder"]

    runtime.start_writer()
    try:
        assert "reserve" in submit(1)["journal_error"]
        assert not tape.exists()
        free.free = 10**9
        assert submit(2)["dropped_raw_events"] == 2
        clock.value += 6
        assert submit(3)["journal_last_write_ms"] == 3
        assert submit(4, price=float("nan"))["journal_error"]
        recovered = submit(5)
        assert recovered["journal_error"] is None and recovered["journal_writer_alive"]
        assert recovered["dropped_raw_events"] == 3
        assert not recovered["queue_overflow"]
    finally:
        runtime.stop_writer()
    assert [r["received_at_ms"] for r in ordered_events(tape)] == [3, 5]
    assert not runtime.status()["recorder"]["journal_writer_alive"]


def test_refuse_linked_tape(tape):
    target = tape.with_suffix(".keep")
    target.write_bytes(b"preserve")
    tape.symlink_to(target)
    with pytest.raises(OSError):
        journal.BtcEventJournal(tape).write({})
    assert target.read_bytes() == b"preserve"
