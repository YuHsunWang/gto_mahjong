import sys

import pytest


@pytest.fixture(autouse=True)
def no_simulation_outlives_its_test(monkeypatch):
    """The server simulates in the background after it answers. Left running, it
    would do so under the next test's patches and be counted there."""
    yield
    api = sys.modules.get("server.api")
    worker = getattr(api, "_PRECOMPUTER", None)
    if worker is not None and worker._thread is not None:
        worker.submit(lambda: None).result(timeout=60)
