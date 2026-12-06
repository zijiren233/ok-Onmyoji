"""Shared setup for tests that use the installed ok-script framework."""

from importlib import import_module
from importlib.util import find_spec
import os
from pathlib import Path
import sys
from unittest import skipUnless


def _load_framework():
    if find_spec("ok") is None and (local_app_data := os.environ.get("LOCALAPPDATA")):
        installed = Path(local_app_data) / "ok-Onmyoji" / "data" / "apps" / "ok-Onmyoji" / "working"
        if (installed / "ok").is_dir():
            sys.path.append(str(installed))
    return import_module("ok") if find_spec("ok") else None


ok = _load_framework()
OK_AVAILABLE = ok is not None
requires_ok = skipUnless(OK_AVAILABLE, "需要 ok-script 框架")
