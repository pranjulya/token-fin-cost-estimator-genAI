"""Keep .env.example honest: every key appears once and maps to a real setting.

It used to list APP_API_KEYS and APP_ADMIN_API_KEYS twice (the second, empty
copy silently won), so `cp .env.example .env` produced a server where every
/v1 call returned 401.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from app.core.config import Settings

ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"
NON_APP_KEYS = {"TEST_DATABASE_URL"}


def _keys() -> list[str]:
    keys = []
    for line in ENV_EXAMPLE.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            keys.append(line.split("=", 1)[0].strip())
    return keys


def test_no_duplicate_keys():
    dupes = [k for k, n in Counter(_keys()).items() if n > 1]
    assert dupes == []


def test_every_app_key_is_a_setting():
    fields = {f"APP_{name.upper()}" for name in Settings.model_fields}
    unknown = [k for k in _keys() if k not in fields and k not in NON_APP_KEYS]
    assert unknown == []


def test_dev_keys_are_set_so_the_quickstart_curls_work():
    values = dict(
        line.split("=", 1)
        for line in ENV_EXAMPLE.read_text().splitlines()
        if "=" in line and not line.startswith("#")
    )
    assert values["APP_API_KEYS"].strip()
    assert values["APP_ADMIN_API_KEYS"].strip()
