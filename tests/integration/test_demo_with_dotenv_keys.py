"""Regression: `make demo` must work when .env sets its own API keys.

The demo only installed its demo keys when APP_API_KEYS was empty. With the
dev keys from .env.example exported by the Makefile, its requests got 401 and
the script crashed with KeyError: 'budget'.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_demo_runs_with_dev_keys_in_env():
    env = {
        **os.environ,
        "APP_API_KEYS": "dev-user-key",
        "APP_ADMIN_API_KEYS": "dev-admin-key",
    }
    result = subprocess.run(  # noqa: S603  (fixed argv, no shell)
        [sys.executable, "scripts/demo.py"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-2000:]
    assert "Demo complete" in result.stdout
