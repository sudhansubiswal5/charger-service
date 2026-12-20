import pytest
from fastapi.testclient import TestClient

from app import create_app


@pytest.fixture
def client():
    """A client around a brand-new, empty store for every test."""
    return TestClient(create_app())
