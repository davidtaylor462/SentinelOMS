from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agents.oms_client import OmsClient
from agents.rag_retriever import HybridRetriever
from oms_simulator.app import create_app
from oms_simulator.store import Store

KNOWLEDGE_BASE = Path(__file__).resolve().parents[2] / "knowledge_base"


@pytest.fixture(scope="session")
def retriever():
    return HybridRetriever(KNOWLEDGE_BASE)


NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def now():
    return NOW


@pytest.fixture
def store():
    return Store(NOW)


@pytest.fixture
def oms(store):
    return OmsClient(TestClient(create_app(store)))
