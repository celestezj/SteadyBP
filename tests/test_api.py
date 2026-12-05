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


def test_delete_appends_tombstone(tmpdir):
    log_path = str(tmpdir.join("bp-log.jsonl"))
    app = create_app(log_path=log_path)
    client = app.test_client()

    read_id = _post(client, "/api/readings",
                    {"arm": "L", "sys": 131, "dia": 94,
                     "ts": "2026-03-05T07:00:00"}).get_json()["event"]["id"]
    body_id = _post(client, "/api/body",
                    {"weight": 76.5, "ts": "2026-03-05T08:00:00"}).get_json()["event"]["id"]

    resp = client.delete("/api/log/" + read_id)
    assert resp.status_code == 201
    tomb = resp.get_json()["event"]
    assert tomb["type"] == "retract" and tomb["target"] == read_id

    left = client.get("/api/log").get_json()["events"]
    assert [e["id"] for e in left] == [body_id]

    # the file itself only grows: two originals plus the tombstone
    with open(log_path, encoding="utf-8") as fh:
        assert len([ln for ln in fh.read().splitlines() if ln.strip()]) == 3

    # deleted reading is gone from analysis too
    resp = _post(client, "/api/analysis",
                 {"periods": ["early"], "sources": ["L"], "aggregations": ["mean"]})
    assert all(not s["points"] for s in resp.get_json()["series"])


def test_delete_unknown_or_forbidden(tmpdir):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")))
    client = app.test_client()
    assert client.delete("/api/log/missing").status_code == 404

    from app.core.events import make_habit
    habit = make_habit(["aerobic30"], ts="2026-03-05T22:00:00")
    app.extensions["store"].append(habit)
    assert client.delete("/api/log/" + habit["id"]).status_code == 400


def test_api_rejects_invalid_values(tmpdir):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")))
    client = app.test_client()

    resp = _post(client, "/api/readings", {"arm": "L", "sys": 10, "dia": 80})
    assert resp.status_code == 400
    assert "高压数值不合法" in resp.get_json()["error"]
    assert "50-300" in resp.get_json()["error"]

    resp = _post(client, "/api/readings", {"arm": "L", "sys": 120, "dia": 80, "hr": 999})
    assert resp.status_code == 400 and "心率" in resp.get_json()["error"]

    resp = _post(client, "/api/body", {"weight": 5})
    assert resp.status_code == 400 and "体重" in resp.get_json()["error"]

    resp = _post(client, "/api/body", {})
    assert resp.status_code == 400 and "至少填写一项" in resp.get_json()["error"]

    # nothing was appended
    assert client.get("/api/log").get_json()["events"] == []


def test_index_footer(tmpdir):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")))
    client = app.test_client()
    html = client.get("/").get_data(as_text=True)
    assert "by muggledy" in html
    assert 'href="https://github.com/celestezj/SteadyBP"' in html
    assert "项目主页" in html
    assert "SteadyBP-data" not in html


def test_sync_status_links_configured_data_repo(tmpdir):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")))
    client = app.test_client()
    resp = client.get("/api/sync/status")
    assert resp.status_code == 200
    remote = resp.get_json()["remote"]
    # Config wins over the checkout's git remote (which points at the code repo).
    assert remote["web_url"] == "https://github.com/celestezj/SteadyBP-data"


def test_api_body_analysis(tmpdir):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")))
    client = app.test_client()
    _post(client, "/api/body", {"weight": 76.5, "ts": "2026-03-01T07:00:00"})
    _post(client, "/api/body", {"waist": 88, "ts": "2026-03-02T07:00:00"})

    resp = _post(client, "/api/analysis", {"body": ["weight", "waist"]})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["mode"] == "body"
    subs = {s["metric"]: s for s in data["subplots"]}
    assert subs["weight"]["series"][0]["points"][0]["y"] == 76.5
    assert subs["waist"]["series"][0]["points"][0]["y"] == 88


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
