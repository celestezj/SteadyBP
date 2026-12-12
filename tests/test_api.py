import json
import os
import subprocess
import time
from datetime import datetime

from app import create_app
from app.core import logstore
from app.core.events import CURRENT_SCHEMA, make_habit, make_reading


def _post(client, path, payload):
    return client.post(path, data=json.dumps(payload), content_type="application/json")


def _group_ids(status):
    out = []
    for group in status["groups"].values():
        out.extend(it["id"] for it in group)
    return out


def test_api_flow(tmpdir):
    log_path = str(tmpdir.join("bp-log.jsonl"))
    app = create_app(log_path=log_path,
                     sync_config_path=str(tmpdir.join("config.json")))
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
    data = resp.get_json()
    status = data["status"]
    assert status["achieved"] is False
    assert status["streak"] == 0
    assert "targets" not in data
    assert data["weekly"]["items"]


def test_checkin_toggle_uses_server_time(tmpdir, monkeypatch):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")),
                     sync_config_path=str(tmpdir.join("config.json")))
    client = app.test_client()
    import app.modules.checkin as checkin_api

    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 3, 5, 23, 30, 0)

    monkeypatch.setattr(checkin_api, "datetime", FakeDatetime)
    resp = _post(client, "/api/checkin/toggle", {
        "item": "aerobic30", "done": True,
        "date": "2020-01-01", "ts": "2020-01-01T00:00:00",
    })
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["event"]["ts"] == "2026-03-05T23:30:00"
    assert "aerobic30" in body["event"]["items"]
    assert body["event"]["achieved"] is False
    assert body["event"]["score"] == 3
    assert body["event"]["bonus"] == 0
    assert body["status"]["score"] == 3
    assert body["status"]["bonus"] == 0
    assert body["status"]["date"] == "2026-03-05"
    assert body["status"]["done"] == ["aerobic30"]
    assert client.get("/api/log").get_json()["events"][0]["ts"] == \
        "2026-03-05T23:30:00"

    # Before 05:00 the bio-day is still the previous calendar day.
    class EarlyDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 3, 6, 3, 0, 0)

    monkeypatch.setattr(checkin_api, "datetime", EarlyDatetime)
    resp = _post(client, "/api/checkin/toggle", {"item": "potassium", "done": True})
    assert resp.status_code == 201
    body = resp.get_json()
    assert body["status"]["date"] == "2026-03-05"
    assert set(body["status"]["done"]) == set(["aerobic30", "potassium"])
    assert body["status"]["score"] == 6
    assert body["status"]["bonus"] == 0


def test_checkin_item_crud(tmpdir):
    log_path = str(tmpdir.join("bp-log.jsonl"))
    cfg_path = str(tmpdir.join("config.json"))
    app = create_app(log_path=log_path, sync_config_path=cfg_path)
    client = app.test_client()

    groups = client.get("/api/checkin/items").get_json()["items"]
    assert groups["must"] and groups["bonus"] and groups["weekly"]

    resp = _post(client, "/api/checkin/items", {"group": "must", "label": "  新项目  "})
    assert resp.status_code == 201
    body = resp.get_json()
    item = body["item"]
    item_id = item["id"]
    assert item["label"] == "新项目" and item["deleted"] is False
    assert item_id.startswith("custom-")
    assert any(it["id"] == item_id for it in body["items"]["must"])
    # The catalog is a per-user snapshot event, not config, and not user data.
    assert client.get("/api/log").get_json()["events"] == []
    catalogs = [e for e in logstore.read_meta(log_path) if e["type"] == "catalog"]
    assert any(it["id"] == item_id and it["deleted"] is False
               for it in catalogs[-1]["items"])

    resp = _post(client, "/api/checkin/toggle", {"item": item_id, "done": True})
    assert resp.status_code == 201
    assert item_id in resp.get_json()["event"]["items"]
    assert client.get("/api/checkin").get_json()["status"]["done"] == [item_id]

    resp = client.delete("/api/checkin/items/" + item_id)
    assert resp.status_code == 201
    assert resp.get_json()["item"]["deleted"] is True
    assert all(it["id"] != item_id for it in resp.get_json()["items"]["must"])
    # The tombstone (with its label) is kept so history still renders.
    catalogs = [e for e in logstore.read_meta(log_path) if e["type"] == "catalog"]
    kept = next(it for it in catalogs[-1]["items"] if it["id"] == item_id)
    assert kept["deleted"] is True and kept["label"] == "新项目"

    status = client.get("/api/checkin").get_json()["status"]
    assert status["done"] == []
    assert item_id not in _group_ids(status)
    assert _post(client, "/api/checkin/toggle",
                 {"item": item_id, "done": True}).status_code == 400
    assert client.delete("/api/checkin/items/" + item_id).status_code == 404

    # A re-added item gets a brand-new id; deleted ids are never recycled.
    again = _post(client, "/api/checkin/items",
                  {"group": "must", "label": "新项目"}).get_json()["item"]
    assert again["id"] != item_id


def test_checkin_history_keeps_removed_and_excludes_later_items(tmpdir):
    cfg_path = str(tmpdir.join("config.json"))
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")),
                     sync_config_path=cfg_path)
    client = app.test_client()

    item_id = _post(client, "/api/checkin/items",
                    {"group": "must", "label": "历史项"}).get_json()["item"]["id"]
    toggle = _post(client, "/api/checkin/toggle",
                   {"item": item_id, "done": True}).get_json()
    today = toggle["status"]["date"]

    client.delete("/api/checkin/items/" + item_id)
    later = _post(client, "/api/checkin/items",
                  {"group": "bonus", "label": "后来新增"}).get_json()["item"]["id"]

    live = client.get("/api/checkin").get_json()["status"]
    assert item_id not in _group_ids(live)
    assert later in _group_ids(live)

    detail = client.get("/api/checkin?date=" + today).get_json()["status"]
    labels = {it["id"]: it["label"]
              for group in detail["groups"].values() for it in group}
    assert labels.get(item_id) == "历史项"
    assert item_id in detail["done"]
    assert later not in labels


def test_checkin_item_validation(tmpdir):
    cfg_path = str(tmpdir.join("config.json"))
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")),
                     sync_config_path=cfg_path)
    client = app.test_client()

    assert _post(client, "/api/checkin/items",
                 {"group": "must", "label": "   "}).status_code == 400
    assert _post(client, "/api/checkin/items",
                 {"group": "nope", "label": "x"}).status_code == 400
    assert _post(client, "/api/checkin/items",
                 {"group": "must", "label": "x" * 41}).status_code == 400
    assert client.delete("/api/checkin/items/does-not-exist").status_code == 404

    assert _post(client, "/api/checkin/toggle",
                 {"item": "", "done": True}).status_code == 400
    assert _post(client, "/api/checkin/toggle",
                 {"item": "aerobic30", "done": "yes"}).status_code == 400
    assert _post(client, "/api/checkin/toggle",
                 {"item": "aerobic30"}).status_code == 400
    assert _post(client, "/api/checkin/toggle",
                 {"item": "unknown", "done": True}).status_code == 400
    assert client.get("/api/log").get_json()["events"] == []
    assert not os.path.exists(cfg_path)


def test_checkin_writes_rejected_when_readonly(tmpdir):
    log_path = tmpdir.join("bp-log.jsonl")
    log_path.write(
        '{"schema": %d, "id": "future", "ts": "2026-03-05T12:00:00", '
        '"type": "habit", "done": []}\n' % (CURRENT_SCHEMA + 1))
    cfg_path = str(tmpdir.join("config.json"))
    app = create_app(log_path=str(log_path), sync_config_path=cfg_path)
    client = app.test_client()

    assert _post(client, "/api/checkin/toggle",
                 {"item": "aerobic30", "done": True}).status_code == 409
    assert _post(client, "/api/checkin/items",
                 {"group": "must", "label": "x"}).status_code == 409
    assert _post(client, "/api/checkin/note",
                 {"text": "x"}).status_code == 409
    assert client.delete("/api/checkin/items/aerobic30").status_code == 409
    assert not os.path.exists(cfg_path)


def test_checkin_calendar(tmpdir):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")),
                     sync_config_path=str(tmpdir.join("config.json")))
    client = app.test_client()

    resp = client.get("/api/checkin/calendar?month=2026-03")
    assert resp.status_code == 200
    assert resp.get_json() == {"month": "2026-03", "days": []}
    assert client.get("/api/checkin/calendar?month=2026-13").status_code == 400
    assert client.get("/api/checkin/calendar?month=hello").status_code == 400

    _post(client, "/api/checkin/toggle", {"item": "aerobic30", "done": True})
    today = client.get("/api/checkin").get_json()["status"]["date"]
    days = client.get(
        "/api/checkin/calendar?month=" + today[:7]).get_json()["days"]
    assert any(d["date"] == today for d in days)


def test_checkin_calendar_uses_recorded_achievement(tmpdir):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")),
                     sync_config_path=str(tmpdir.join("config.json")))
    app.extensions["store"].append(make_habit(
        ["bp_am_pm"], items=["bp_am_pm"], achieved=True,
        ts="2026-03-02T22:00:00"))
    client = app.test_client()
    days = client.get(
        "/api/checkin/calendar?month=2026-03").get_json()["days"]
    assert days == [{"date": "2026-03-02", "done_count": 1,
                     "achieved": True}]
    status = client.get("/api/checkin?date=2026-03-02").get_json()["status"]
    assert status["achieved"] is True


def test_checkin_history_endpoint(tmpdir, monkeypatch):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")),
                     sync_config_path=str(tmpdir.join("config.json")))
    import app.modules.checkin as checkin_api

    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 3, 5, 12, 0, 0)

    monkeypatch.setattr(checkin_api, "datetime", FakeDatetime)
    items = ["bp_am_pm", "potassium"]
    store = app.extensions["store"]
    store.append(make_habit(["bp_am_pm"], items=items, score=3,
                            ts="2026-03-01T12:00:00"))
    store.append(make_habit(["bp_am_pm", "potassium"], items=items,
                            score=6, ts="2026-03-03T12:00:00"))
    client = app.test_client()

    resp = client.get("/api/checkin/history")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["start"] == "2026-03-01"
    assert data["end"] == "2026-03-05"
    assert len(data["days"]) == 5
    by = {d["date"]: d for d in data["days"]}
    assert by["2026-03-01"]["score"] == 3
    assert by["2026-03-02"]["score"] == 0
    assert by["2026-03-02"]["done_count"] == 0
    assert by["2026-03-03"]["score"] == 6
    assert by["2026-03-04"]["score"] == 0
    assert by["2026-03-05"]["score"] == 0
    assert all("bonus" in d for d in data["days"])
    assert by["2026-03-03"]["bonus"] == 0
    assert data["weights"] == {"must": 3, "bonus": 2, "weekly": 1}
    assert data["streak_bonus"]["a1"] == 3
    assert data["streak_bonus"]["a7"] == 60


def test_checkin_history_reports_streak_bonus(tmpdir, monkeypatch):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")),
                     sync_config_path=str(tmpdir.join("config.json")))
    import app.modules.checkin as checkin_api

    class FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 3, 7, 12, 0, 0)

    monkeypatch.setattr(checkin_api, "datetime", FakeDatetime)
    items = ["bp_am_pm", "potassium"]
    store = app.extensions["store"]
    for day in range(1, 8):
        store.append(make_habit(items, items=items, achieved=True, score=6,
                                ts="2026-03-%02dT12:00:00" % day))

    data = app.test_client().get("/api/checkin/history").get_json()
    by = {d["date"]: d for d in data["days"]}
    assert by["2026-03-01"]["bonus"] == 0
    assert by["2026-03-07"]["bonus"] == 3


def test_checkin_history_empty(tmpdir):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")),
                     sync_config_path=str(tmpdir.join("config.json")))
    data = app.test_client().get("/api/checkin/history").get_json()
    assert data["days"] == []
    assert data["start"] is None
    assert data["end"]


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


def test_sync_status_shows_configured_ssh_remote(tmpdir):
    sync_config_path = str(tmpdir.join("config.json"))
    with open(sync_config_path, "w", encoding="utf-8") as fh:
        json.dump({"git_url": "git@celestezj:celestezj/SteadyBP-data.git"}, fh)
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")),
                     sync_config_path=sync_config_path)
    client = app.test_client()
    resp = client.get("/api/sync/status")
    assert resp.status_code == 200
    assert resp.get_json()["remote"] == {
        "ssh_url": "git@celestezj:celestezj/SteadyBP-data.git",
        "web_url": "https://github.com/celestezj/SteadyBP-data",
        "configured": True,
    }


def test_sync_settings_save_and_clear(tmpdir):
    sync_config_path = str(tmpdir.join("config.json"))
    app = create_app(log_path=str(tmpdir.join("data", "bp-log.jsonl")),
                     sync_config_path=sync_config_path)
    client = app.test_client()

    resp = _post(client, "/api/sync/settings",
                 {"ssh_url": "git@github.com:me/SteadyBP-data.git"})
    assert resp.status_code == 200
    assert resp.get_json()["remote"] == {
        "ssh_url": "git@github.com:me/SteadyBP-data.git",
        "web_url": "https://github.com/me/SteadyBP-data",
        "configured": True,
    }
    with open(sync_config_path, encoding="utf-8") as fh:
        saved = json.load(fh)
    assert saved["git_url"] == "git@github.com:me/SteadyBP-data.git"
    assert saved["branch"] == "main"
    assert saved["data_path"] == "bp-log.jsonl"

    remote = client.get("/api/sync/status").get_json()["remote"]
    assert remote["ssh_url"] == "git@github.com:me/SteadyBP-data.git"
    assert remote["web_url"] == "https://github.com/me/SteadyBP-data"

    # Clearing stores an explicit null so the default does not reappear.
    resp = _post(client, "/api/sync/settings", {"ssh_url": ""})
    assert resp.status_code == 200
    assert resp.get_json()["remote"]["configured"] is False
    with open(sync_config_path, encoding="utf-8") as fh:
        saved = json.load(fh)
    assert saved["git_url"] is None
    assert client.get("/api/sync/status").get_json()["remote"]["configured"] is False


def test_sync_settings_reject_non_ssh(tmpdir):
    sync_config_path = str(tmpdir.join("config.json"))
    with open(sync_config_path, "w", encoding="utf-8") as fh:
        json.dump({"git_url": "git@github.com:me/SteadyBP-data.git"}, fh)
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")),
                     sync_config_path=sync_config_path)
    client = app.test_client()
    for bad in ("https://github.com/me/SteadyBP-data.git",
                "/srv/git/data.git",
                "git@github.com:onlyowner"):
        resp = _post(client, "/api/sync/settings", {"ssh_url": bad})
        assert resp.status_code == 400, (bad, resp.get_json())
    # Nothing was written; the configured remote is unchanged.
    remote = client.get("/api/sync/status").get_json()["remote"]
    assert remote["configured"] is True


def test_sync_job_api_pushes_data_to_local_remote(tmpdir):
    bare = str(tmpdir.join("data.git"))
    os.makedirs(bare)
    subprocess.run(["git", "init", "--bare", "-q", bare], check=True)

    # data/ is its own repository (origin = the private data repo).
    data = str(tmpdir.join("project", "data"))
    os.makedirs(data)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=data, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=data,
                   check=True)
    subprocess.run(["git", "config", "user.name", "tester"], cwd=data,
                   check=True)
    log_path = os.path.join(data, "bp-log.jsonl")
    logstore.write_log(log_path, [make_reading("L", 120, 80, event_id="job1")])
    subprocess.run(["git", "add", "-A"], cwd=data, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=data, check=True)
    subprocess.run(["git", "remote", "add", "origin", bare], cwd=data,
                   check=True)

    sync_config_path = str(tmpdir.join("config.json"))
    with open(sync_config_path, "w", encoding="utf-8") as fh:
        json.dump({"git_url": bare}, fh)

    app = create_app(log_path=log_path, sync_config_path=sync_config_path)
    client = app.test_client()
    resp = client.post("/api/sync/jobs", data=json.dumps({}),
                       content_type="application/json")
    assert resp.status_code == 202
    job_id = resp.get_json()["job"]["id"]

    job = None
    deadline = time.time() + 30
    while time.time() < deadline:
        state = client.get("/api/sync/jobs/" + job_id)
        assert state.status_code == 200
        job = state.get_json()
        if job["state"] != "running":
            break
        time.sleep(0.05)

    assert job is not None and job["state"] == "finished", job
    assert job["result"]["status"] == "ok", job
    assert job["result"]["local_added"] == 1

    show = subprocess.run(
        ["git", "show", "main:bp-log.jsonl"], cwd=bare,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True)
    assert show.returncode == 0, show.stderr
    assert json.loads(show.stdout.strip())["id"] == "job1"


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


def test_checkin_note_round_trip(tmpdir):
    app = create_app(log_path=str(tmpdir.join("bp-log.jsonl")),
                     sync_config_path=str(tmpdir.join("config.json")))
    client = app.test_client()
    today = client.get("/api/checkin").get_json()["status"]["date"]
    assert client.get("/api/checkin").get_json()["note"] == ""

    resp = _post(client, "/api/checkin/note",
                 {"text": "  今天状态不错\n晚饭少盐  ",
                  "date": "2020-01-01", "ts": "2020-01-01T00:00:00"})
    assert resp.status_code == 201
    assert resp.get_json()["event"]["type"] == "note"
    assert resp.get_json()["event"]["text"] == "今天状态不错\n晚饭少盐"
    assert resp.get_json()["note"] == "今天状态不错\n晚饭少盐"
    assert client.get("/api/checkin").get_json()["note"] == \
        "今天状态不错\n晚饭少盐"
    # The note belongs to the server's current bio-day, not the client's date.
    assert client.get("/api/checkin?date=" + today).get_json()["note"] == \
        "今天状态不错\n晚饭少盐"
    assert client.get("/api/checkin?date=2020-01-01").get_json()["note"] == ""

    _post(client, "/api/checkin/note", {"text": "改一下"})
    assert client.get("/api/checkin").get_json()["note"] == "改一下"

    resp = _post(client, "/api/checkin/note", {"text": "   "})
    assert resp.status_code == 201
    assert client.get("/api/checkin").get_json()["note"] == ""

    assert _post(client, "/api/checkin/note",
                 {"text": 5}).status_code == 400
    assert _post(client, "/api/checkin/note",
                 {"text": "x" * 201}).status_code == 400
