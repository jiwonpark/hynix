"""Encoding for JSON-native bot documents and public API snapshots.

Large histories are written synchronously before order submission. Keep the
atomic write and fsync policies in the callers, but avoid Python's indented
encoder and the object-by-object deepcopy walk on the asyncio thread.
"""
import json

try:
    from pydantic_core import from_json, to_json
except ImportError:  # standalone tools without the API dependencies
    from_json = to_json = None


def encode(value, *, allow_nan=False):
    if to_json is not None:
        try:
            data = to_json(value, inf_nan_mode="constants")
        except (TypeError, ValueError):
            # Older releases and exceptional input take the original path.
            pass
        else:
            if allow_nan or (b"NaN" not in data and b"Infinity" not in data):
                return data
    # Preserve strict JSON rejection of non-finite values. A string containing
    # "NaN" or "Infinity" remains valid and is serialized normally.
    return json.dumps(value, allow_nan=allow_nan, separators=(",", ":")).encode("utf-8")


def public_copy(value):
    """Detach nested, JSON-ready response fields from the cached snapshot."""
    data = encode(value)
    if from_json is not None:
        try:
            return from_json(data, cache_strings="keys")
        except TypeError:
            pass
    return json.loads(data)
