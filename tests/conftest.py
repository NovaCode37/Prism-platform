import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import modules as modules_pkg


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch):
    monkeypatch.setattr(modules_pkg, "RETRY_BACKOFF_SECONDS", 0)
