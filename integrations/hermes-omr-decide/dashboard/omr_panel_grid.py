"""Read Routage's grid without exposing its path or contents on failure."""

import json
import re
from pathlib import Path

EFFORTS = (None, "none", "low", "medium", "high", "xhigh", "max")
LEVELS = {"haiku": "easy", "sonnet": "medium", "opus": "hard"}


def load_grid(path):
    try:
        data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError, ValueError, TypeError) as exc:
        raise ValueError("invalid routing grid") from exc
    try:
        result = {}
        for route, level in LEVELS.items():
            cell = data["other"][level]
            model, provider, effort = cell["model"], cell["provider"], cell["effort"]
            if not isinstance(model, str) or not model.strip() or len(model) > 256:
                raise ValueError()
            if not isinstance(provider, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._:-]{0,99}", provider):
                raise ValueError()
            if effort not in EFFORTS:
                raise ValueError()
            result[route] = {"model": model, "provider": provider, "effort": effort}
        return result
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("invalid routing grid") from exc
