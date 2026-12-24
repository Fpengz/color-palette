from io import BytesIO

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import vision
from app.main import app

client = TestClient(app)


def upload(**data):
    image = BytesIO()
    Image.new("RGB", (90, 50), "red").save(image, "PNG")
    return client.post("/api/vision", data=data, files={"file": ("cup.png", image.getvalue(), "image/png")})


def test_embedding_and_optional_local_caption(monkeypatch):
    class Encoder:
        def run(self, _, inputs):
            assert inputs["input"].shape == (1, 3, 224, 224)
            return [np.array([[3.0, 4.0]])]

    async def post(self, url, json):
        assert url.startswith("http://127.0.0.1:11434/api/")
        if url.endswith("show"):
            result = {"capabilities": ["vision"]}
        else:
            assert json["messages"][0]["images"][0]
            result = {"message": {"content": '{"label":"Red cup"}'}}
        return httpx.Response(200, request=httpx.Request("POST", url), json=result)

    monkeypatch.setattr(vision, "_encoder", Encoder)
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    assert upload(caption_model="local-vl").json() == {
        "version": vision.VERSION, "vector": [0.6, 0.8], "caption": "Red cup"
    }
    assert upload().json()["caption"] == ""


def test_vision_rejects_invalid_uploads_and_model_paths():
    assert client.post("/api/vision", files={"file": ("fake.png", b"bad")}).status_code == 400
    assert upload(caption_model="https://outside.invalid?").status_code == 422


def test_unavailable_encoder_is_recoverable(monkeypatch):
    def fail():
        raise OSError("private detail")

    monkeypatch.setattr(vision, "_encoder", fail)
    response = upload()
    assert response.status_code == 503
    assert response.json()["detail"] == {"code": "model_unavailable"}


@pytest.mark.skipif(not vision.WEIGHTS.exists(), reason="optional local weights not cached")
def test_local_features_separate_demo_products():
    from pathlib import Path

    def vector(name):
        return np.array(vision.describe(Path("example", name + ".png").read_bytes(), False)[0])

    cup = vector("coral-cup")
    assert cup.shape == (1280,)
    assert cup @ cup == pytest.approx(1, abs=0.0001)
    assert cup @ vector("teal-crate") < 0.72
    smaller = Image.open("example/coral-cup.png").convert("RGB")
    smaller.thumbnail((288, 288))
    copy = BytesIO()
    smaller.save(copy, "JPEG", quality=50)
    assert cup @ vision.describe(copy.getvalue(), False)[0] > 0.72
