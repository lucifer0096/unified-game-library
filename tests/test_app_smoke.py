from streamlit.testing.v1 import AppTest
from pathlib import Path


def test_app_smoke():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=30)
    at.run()
    assert not at.exception
    # hero metrics present (rendered)
    assert len(at.metric) >= 6
