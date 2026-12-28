import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
NOTES = {"target": [60, 0, 2], "measured": [57, 1, 4]}


@pytest.mark.parametrize("origin,status", [
    (None, 200), ("http://testserver", 200), ("https://example.com", 403), ("http://testserver:9999", 403), ("null", 403),
])
def test_only_this_site_may_send_requests(origin, status):
    headers = {"Origin": origin} if origin else {}
    assert client.post("/api/lab/compare", json=NOTES, headers=headers).status_code == status


def test_other_host_names_are_refused():
    assert client.get("/api/health", headers={"Host": "attacker.example"}).status_code == 400


@pytest.mark.parametrize("path", ["/", "/records", "/static/app.js"])
def test_pages_cannot_be_framed_and_are_checked_for_updates(path):
    headers = client.get(path).headers
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff" and headers["cache-control"] == "no-cache"


def test_the_api_reference_can_load_its_viewer():
    assert "content-security-policy" not in client.get("/docs").headers


@pytest.mark.parametrize("path,media_type", [
    ("app.js", "text/javascript"), ("agent.css", "text/css"), ("manrope.woff2", "font/woff2"),
])
def test_browsers_accept_the_file_types(path, media_type):
    """Windows can call scripts plain text, and nosniff then stops the pages from working."""
    assert client.get("/static/" + path).headers["content-type"].split(";")[0] == media_type
