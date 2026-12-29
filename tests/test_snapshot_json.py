import json

import pytest

from backend import snapshot_json


@pytest.mark.parametrize("native", [True, False])
def test_state_json_and_cache_copies(monkeypatch, native):
    if not native:
        monkeypatch.setattr(snapshot_json, "to_json", None)
        monkeypatch.setattr(snapshot_json, "from_json", None)
    event = {"symbol": "ETHUSDT", "price": 1546.5, "order_id": 123456789012345678901,
             "qty": 0.000000018, "ok": True, "note": "체결", "fill": None}
    value = {"history": [event], "enabled": False}
    assert json.loads(snapshot_json.encode(value)) == value
    clone = snapshot_json.public_copy(value)
    assert clone == value
    clone["history"][0]["qty"] = 0
    assert event["qty"] != 0
    assert json.loads(snapshot_json.encode({"message": "Infinity and NaN"}))["message"] == "Infinity and NaN"
    for bad in (float("inf"), float("-inf"), float("nan")):
        with pytest.raises(ValueError):
            snapshot_json.encode({"nested": [bad]})
