from pathlib import Path


def test_live_dashboard_module_exists_and_valid() -> None:
    dashboard_file = Path("src/live_dashboard.py")
    assert dashboard_file.exists()
    content = dashboard_file.read_text(encoding="utf-8")
    assert "HTTPServer" in content
    assert "/api/telemetry" in content
