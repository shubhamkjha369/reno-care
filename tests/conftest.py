"""Test suite configuration isolating SQLite writes from any live user Streamlit session."""

import pytest

import services.patient_service as patient_service


@pytest.fixture(autouse=True)
def clean_demo_db(tmp_path, monkeypatch):
    monkeypatch.setattr(patient_service, "DB_PATH", tmp_path / "test_prototype_state.db")
    patient_service.init_storage(force_reset=True)
    yield
