from __future__ import annotations

import copy

import pytest

from guarded_ops_agent import tools
from guarded_ops_agent.storage import RunStore

_ORIGINAL_SERVERS = copy.deepcopy(tools.SERVERS)


@pytest.fixture(autouse=True)
def reset_servers():
    """Restore the mock server registry before every test.

    tools.SERVERS is process-global mutable state — write tools mutate it in
    place, so tests must not leak state into one another.
    """
    tools.SERVERS.clear()
    tools.SERVERS.update(copy.deepcopy(_ORIGINAL_SERVERS))
    yield
    tools.SERVERS.clear()
    tools.SERVERS.update(copy.deepcopy(_ORIGINAL_SERVERS))


@pytest.fixture
def run_store(tmp_path):
    return RunStore(base_dir=tmp_path / "runs")
