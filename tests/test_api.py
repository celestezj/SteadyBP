import json

from app import create_app


def _post(client, path, payload):
    return client.post(path, data=json.dumps(payload), content_type="application/json")


def test_api_flow(tmpdir):
    log_path = str(tmpdir.join("bp-log.jsonl"))
    app = create_app(log_path=log_path)
    client = app.test_client()

    resp = _post(client, "/api/readings",
                 {"arm": "L", "sys": 131, "dia": 94, "hr": 76,
                  "ts": "2026-03-05T07:00:00"})
    assert resp.status_code == 201

    resp = _post(client, "/api/body", {"waist": 88, "ts": "2026-03-05T08:00:00"})
    assert resp.status_code == 201

    resp = client.get("/api/log")
    assert resp.status_code == 200
    assert len(resp.get_json()["events"]) == 2
    assert resp.get_json()["readonly"] is False

    resp = _post(client, "/api/analysis",
                 {"periods": ["early"], "sources": ["L"], "aggregations": ["mean"]})
    assert resp.status_code == 200
    assert resp.get_json()["mode"] == "aggregate"

    resp = client.get("/api/analysis/drilldown?date=2026-03-05")
    assert resp.status_code == 200
    assert resp.get_json()["date"] == "2026-03-05"

    resp = client.get("/api/modules")
    assert resp.status_code == 200
    assert len(resp.get_json()["modules"]) == 4

    resp = client.get("/api/checkin?date=2026-03-05")
    assert resp.status_code == 200
    status = resp.get_json()["status"]
    assert status["achieved"] is False
    assert status["streak"] == 0


def test_api_normalizes_minute_timestamp(tmpdir):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")))
    client = app.test_client()

    resp = _post(client, "/api/readings",
                 {"arm": "R", "sys": 120, "dia": 80, "ts": "2026-03-05T09:15"})
    assert resp.status_code == 201
    event = resp.get_json()["event"]
    assert event["ts"] == "2026-03-05T09:15:00"

    resp = client.get("/api/analysis/drilldown?date=2026-03-05")
    assert resp.status_code == 200
    assert resp.get_json()["sessions"][0]["readings"][0]["time"] == "09:15"
