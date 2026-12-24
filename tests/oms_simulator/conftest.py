from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from oms_simulator.app import create_app
from oms_simulator.store import Store

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def now():
    return NOW


@pytest.fixture
def store(now):
    return Store(now)


@pytest.fixture
def client(store):
    return TestClient(create_app(store))
