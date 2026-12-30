import pytest
import requests


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """No test may reach the Judicial Yuan website."""

    def refuse(*args, **kwargs):
        raise AssertionError('a test tried to use the network')

    monkeypatch.setattr(requests.Session, 'request', refuse)
