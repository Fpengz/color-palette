import csv
import sqlite3
from io import StringIO

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.records import store

client = TestClient(app)
GRID = list(range(400, 701, 10))


@pytest.fixture(autouse=True)
def data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("CHROMIX_DATA", str(tmp_path))
    return tmp_path


def job_input(**changes) -> dict:
    return {
        "code": "G-001", "customer_code": "C-07", "tolerance": 1.0,
        "conditions": {"instrument": "Meter"}, "target": {"lab": [52, -0.4, -1.2]}, **changes,
    }


def sample_input(*labs, **changes) -> dict:
    return {
        "materials": [{"material": "PP", "lot": "A1", "mass_g": 990}, {"material": "Black", "lot": "B2", "mass_g": 10}],
        "readings": [{"lab": lab} for lab in labs or [[52.5, -0.4, -1.2]]], **changes,
    }


def new_job(**changes) -> dict:
    response = client.post("/api/records/jobs", json=job_input(**changes))
    assert response.status_code == 201, response.text
    return response.json()


def add(job: dict, *labs, **changes) -> dict:
    response = client.post(f"/api/records/jobs/{job['id']}/samples", json=sample_input(*labs, **changes))
    assert response.status_code == 201, response.text
    return response.json()["samples"][-1]


def finalize(sample: dict, decision="accepted"):
    return client.post(
        f"/api/records/samples/{sample['id']}/finalize", json={"decision": decision, "decided_by": "Master"}
    )


def reason(response) -> str:
    return response.json()["detail"]["reason_code"]


def flat(value: float) -> dict:
    return {"spectrum": {"wavelengths_nm": GRID, "reflectance": [value] * 31}}


def test_rounds_are_numbered_and_compared_with_the_target() -> None:
    job = new_job()
    first = add(job, [53, -0.4, -1.2], [54, -0.4, -1.2])
    second = add(job, [52.2, -0.4, -1.2], adjustment="More black")

    assert [first["code"], second["code"]] == ["G-001-01", "G-001-02"]
    assert first["result"]["mean_lab"] == [53.5, -0.4, -1.2]
    assert first["result"]["delta_lab"] == [1.5, 0, 0]
    assert first["result"]["spread"] > 0
    assert not first["result"]["within_tolerance"]
    assert second["result"]["within_tolerance"]
    assert second["result"]["spread"] is None
    assert "repeat_readings" in second["missing"] and "thickness" in second["missing"]
    [listed] = client.get("/api/records/jobs").json()["jobs"]
    assert (listed["sample_count"], listed["latest_delta_e"]) == (2, second["result"]["delta_e"])


def test_the_job_formula_is_used() -> None:
    sample = add(new_job(formula="de76"), [55, 3.6, -1.2])
    assert sample["result"]["delta_e"] == 5


def test_spectra_give_lab_under_the_job_conditions_and_a_second_illuminant() -> None:
    job = new_job(target=flat(0.2))
    assert job["target_lab"] == pytest.approx([51.8372, 0, 0], abs=1e-3)
    sample = add(job, readings=[flat(0.2), flat(0.2)])
    assert sample["result"]["mean_lab"] == pytest.approx([51.8372, 0, 0], abs=1e-3)
    assert sample["result"]["delta_e"] == 0
    assert sample["result"]["other_illuminant"] == {"name": "A", "delta_e": 0}


def test_mixed_reading_sources_are_flagged() -> None:
    sample = add(new_job(target=flat(0.2)))
    assert "same_source" in sample["missing"]
    assert sample["result"]["other_illuminant"] is None


def test_drafts_can_change_until_finalized() -> None:
    job = new_job()
    sample = add(job)
    edited = client.put(f"/api/records/samples/{sample['id']}", json=sample_input([52, -0.4, -1.2]))
    assert edited.json()["samples"][0]["result"]["delta_e"] == 0

    final = finalize(sample, "rejected").json()
    assert final["locked"] and final["samples"][0]["decision"] == "rejected"
    assert final["samples"][0]["decided_by"] == "Master"
    assert reason(client.put(f"/api/records/samples/{sample['id']}", json=sample_input())) == "sample_locked"
    assert reason(finalize(sample)) == "sample_locked"
    assert reason(client.put(f"/api/records/jobs/{job['id']}", json=job_input(tolerance=9))) == "job_locked"
    assert add(job)["number"] == 2


def test_the_database_itself_protects_finalized_samples(data_folder) -> None:
    sample = add(new_job())
    finalize(sample)
    with sqlite3.connect(data_folder / "chromix.db") as db:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE samples SET content = '{}'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM samples")


def test_finalizing_needs_materials_and_a_reading() -> None:
    job = new_job()
    assert reason(finalize(add(job, readings=[]))) == "sample_incomplete"
    assert reason(finalize(add(job, materials=[]))) == "sample_incomplete"


def test_jobs_have_unique_codes_and_keep_their_samples() -> None:
    job = new_job()
    duplicate = client.post("/api/records/jobs", json=job_input(code=" g-001 "))
    assert (duplicate.status_code, reason(duplicate)) == (409, "job_code_taken")
    empty = new_job(code="G-002")
    assert client.delete(f"/api/records/jobs/{empty['id']}").status_code == 204
    add(job)
    assert reason(client.delete(f"/api/records/jobs/{job['id']}")) == "job_has_samples"
    assert client.get("/api/records/jobs/999").status_code == 404


@pytest.mark.parametrize("change", [
    {"tolerance": 0}, {"tolerance": "NaN"}, {"code": "  "}, {"target": {}}, {"target": {"lab": [101, 0, 0]}},
    {"target": {"lab": [50, 0, 0], **flat(0.2)}}, {"unknown": 1},
])
def test_invalid_jobs_are_rejected(change: dict) -> None:
    assert client.post("/api/records/jobs", json=job_input(**change)).status_code == 422


def test_backup_restores_every_record(data_folder, monkeypatch, tmp_path_factory) -> None:
    job = new_job()
    finalize(add(job))
    response = client.get("/api/records/backup")
    assert ".db" in response.headers["content-disposition"]
    before = client.get(f"/api/records/jobs/{job['id']}").json()

    restored = tmp_path_factory.mktemp("restored")
    (restored / "chromix.db").write_bytes(response.content)
    monkeypatch.setenv("CHROMIX_DATA", str(restored))
    assert client.get(f"/api/records/jobs/{job['id']}").json() == before


def test_a_daily_copy_holds_the_records_from_before_the_first_change(data_folder, monkeypatch) -> None:
    new_job()
    folder = data_folder / "backups"
    assert not folder.exists()  # The file was new, so there was nothing to lose.
    folder.mkdir()
    for day in range(10, 26):
        (folder / f"chromix-202001{day}.db").touch()
    client.get("/api/records/jobs")
    assert len(list(folder.iterdir())) == 16  # Reading changes nothing.
    new_job(code="SECOND")
    new_job(code="THIRD")
    copies = sorted(folder.iterdir())
    assert len(copies) == store.DAILY_COPIES
    saved = sqlite3.connect(copies[-1])
    assert [row[0] for row in saved.execute("SELECT code FROM jobs")] == [client.get("/api/records/jobs").json()["jobs"][-1]["code"]]
    saved.close()


def test_a_failed_daily_copy_does_not_stop_a_save(data_folder) -> None:
    new_job()
    (data_folder / "backups").write_text("in the way")
    new_job(code="SECOND")
    assert len(client.get("/api/records/jobs").json()["jobs"]) == 2


def test_reading_does_not_wait_for_a_change_in_progress() -> None:
    new_job()
    with store._database(write=True):
        assert client.get("/api/records/jobs").status_code == 200


def test_a_newer_database_is_left_alone(data_folder) -> None:
    new_job()
    with sqlite3.connect(data_folder / "chromix.db") as db:
        db.execute(f"PRAGMA user_version = {store.SCHEMA_VERSION + 1}")
    assert reason(client.get("/api/records/jobs")) == "records_newer_version"


def test_an_unreadable_database_is_reported(data_folder) -> None:
    (data_folder / "chromix.db").write_bytes(b"not a database" * 100)
    response = client.get("/api/records/jobs")
    assert (response.status_code, reason(response)) == (503, "records_unavailable")


def test_csv_export_opens_safely_in_excel() -> None:
    job = new_job(code="灰/01")
    add(job, adjustment="=HYPERLINK(1)")
    response = client.get(f"/api/records/jobs/{job['id']}/export.csv?lang=zh")
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert "%E7%81%B0%2F01.csv" in response.headers["content-disposition"]
    header, row = csv.reader(StringIO(response.content.decode("utf-8-sig")))
    record = dict(zip(header, row, strict=True))
    assert record["样品编号"] == "灰/01-01"
    assert record["本轮调整"] == "'=HYPERLINK(1)"
    assert record["Δa*"] == "0.0" and record["b*"] == "-1.2"
    assert (record["PP (g)"], record["Black 批号"]) == ("990.0", "B2")
    conditions = job["conditions"]
    assert (record["光源"], record["观察者"]) == (conditions["illuminant"], f"{conditions['observer']}°")
    assert record["测量几何"] in ("d/8°", "45°/0°")


def test_spectrum_text_is_parsed_without_saving() -> None:
    text = "\n".join(f"{nm},4" for nm in GRID)
    response = client.post("/api/records/spectra/parse", json={"text": text, "unit": "percent"})
    assert response.json()["readings"][0]["spectrum"]["reflectance"][0] == 0.04
    assert client.get("/api/records/jobs").json() == {"jobs": []}


def test_other_host_names_are_refused() -> None:
    assert client.get("/api/records/jobs", headers={"host": "example.com"}).status_code == 400
    assert client.get("/api/records/jobs", headers={"host": "127.0.0.1:8000"}).status_code == 200
