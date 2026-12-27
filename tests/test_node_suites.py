"""Run the page's node test files with the rest of the suite, so CI sees them."""

import subprocess
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent


@pytest.mark.parametrize("suite", sorted(TESTS.glob("*.mjs")), ids=lambda path: path.name)
def test_node_suite(suite):
    result = subprocess.run(
        ["node", "--test", str(suite)],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
