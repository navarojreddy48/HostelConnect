import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("key", [None, "", "too-short"])
def test_backend_refuses_to_start_without_a_signing_key(key):
    env = {name: value for name, value in os.environ.items() if name != "AUTH_SECRET_KEY"}
    if key is not None:
        env["AUTH_SECRET_KEY"] = key
    result = subprocess.run(
        [sys.executable, "-c", "import app"],
        cwd=Path(__file__).resolve().parents[2], env=env, capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "AUTH_SECRET_KEY must be set" in result.stderr
