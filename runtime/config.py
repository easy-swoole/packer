"""Load user-supplied JSON without silently discarding duplicate keys."""
import json
from pathlib import Path


def read_config(path: Path):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key {key!r}")
            result[key] = value
        return result

    try:
        return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
