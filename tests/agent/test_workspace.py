import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
request = {"locale": "en", "question": "What is the peak?"}


def test_workspace_without_lab(monkeypatch):
    async def post(self, url, **kwargs):
        messages = kwargs["json"]["messages"]
        assert "450" not in messages[0]["content"]
        assert "450" in messages[1]["content"] and "resin" in messages[1]["content"]
        assert messages[-1]["content"] == request["question"]
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"message": {"content": "450 nm"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    response = client.post("/api/agent/chat", json={
        **request, "workspace": "peak 450 nm", "memory": "resin",
    })
    assert response.json() == {"answer": "450 nm"}


@pytest.mark.parametrize("name,status", [("emission", 200), ("unknown", 503)])
def test_workspace_only_returns_known_tools(monkeypatch, name, status):
    async def post(self, url, **kwargs):
        call = {"function": {"name": name, "arguments": {"extra": 123}}}
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"message": {"tool_calls": [call]}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    response = client.post("/api/agent/chat", json=request)
    assert response.status_code == status
    if status == 200:
        assert response.json() == {"skill": name}


def test_workspace_limit():
    response = client.post("/api/agent/chat", json={**request, "workspace": "x" * 3001})
    assert response.status_code == 422


def test_hex_comparison_can_be_used_for_lab_followups():
    response = client.post("/api/lab/from-hex", json=["#FFFFFF", "#000000"])
    assert response.status_code == 200
    data = response.json()
    assert data["delta_e_00"] == pytest.approx(100)
    assert client.post("/api/lab/compare", json=data).status_code == 200


@pytest.mark.parametrize("colors", [["#123", "#FFFFFF"], ["#123456"], ["#GGGGGG", "#FFFFFF"]])
def test_hex_comparison_requires_two_rgb_colors(colors):
    assert client.post("/api/lab/from-hex", json=colors).status_code == 422
