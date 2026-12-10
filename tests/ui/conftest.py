"""UI unit tests never need a live container engine."""

import pytest


@pytest.fixture(autouse=True)
def no_container_probe(monkeypatch):
    monkeypatch.setattr('mush.ui.adapt.container_problem', lambda cfg: 'needs the container engine')
