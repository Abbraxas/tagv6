"""Premium emoji map (character -> custom emoji id) loaded from premium_emojis.json."""
import json
import os


def _norm(ch: str) -> str:
    return ch.replace("️", "")


def _load_ids() -> dict[str, str]:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "premium_emojis.json")
    ids: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        for pack in data.values():            # first pack wins, first id of each emoji wins
            for ch, lst in pack.items():
                if lst:
                    ids.setdefault(_norm(ch), lst[0])
    except (OSError, ValueError):
        pass
    return ids


IDS = _load_ids()
