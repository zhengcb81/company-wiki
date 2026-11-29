"""Launch the documented RF scripts as subprocesses from integration fixtures."""

import json
import os
from pathlib import Path
import subprocess
import sys


def run_rf(entry, *, cwd, arguments=(), request=None, pythonpath=None):
    root = Path(os.environ["RF_CODE_ROOT"])
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    if pythonpath is not None:
        env["PYTHONPATH"] = str(pythonpath)
    body = b"" if request is None else json.dumps(request, ensure_ascii=False).encode("utf-8")
    return subprocess.run(
        [sys.executable, "-B", str(root / "scripts" / entry), *map(str, arguments)],
        cwd=cwd, env=env, input=body, capture_output=True, timeout=100, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
