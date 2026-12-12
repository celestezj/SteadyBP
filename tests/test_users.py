import json

from app import create_app
from app.core import identity
from app.core import logstore
from app.core.events import (CURRENT_SCHEMA, DEFAULT_USER, make_catalog,
                            make_reading, make_user)


def _post(client, path, payload):
    return client.post(path, data=json.dumps(payload),
                       content_type="application/json")


def _app(tmpdir):
    return create_app(
        log_path=str(tmpdir.join("bp-log.jsonl")),
        config_path=str(tmpdir.join("data-config.json")),
        sync_config_path=str(tmpdir.join("config.json")))


def _create(client, name):
    return _post(client, "/api/users", {"name": name}).get_json()["user"]


# --- roster derivation -------------------------------------------------------

def test_roster_defaults_to_builtin_user():
    roster = identity.derive_roster([])
    assert [(u["id"], u["name"]) for u in roster] == [(DEFAULT_USER, "我")]
    assert roster[0]["builtin"] is True


def test_roster_latest_name_wins_and_soft_delete_hides():
    meta = [
        make_user("b", "爸爸", ts="2026-03-01T10:00:00", event_id="e1"),
        make_user("b", "老爸", ts="2026-03-02T10:00:00", event_id="e2"),
        make_user("c", "妈妈", ts="2026-03-01T09:00:00", event_id="e3"),
    ]
    roster = identity.derive_roster(meta)
    assert [u["name"] for u in roster] == ["我", "妈妈", "老爸"]
    # Same user id, latest event by (ts, id).
    assert identity.derive_roster(meta + [
        make_user("b", "老爸爸", ts="2026-03-02T10:00:00", event_id="e4"),
    ])[2]["name"] == "老爸爸"

    deleted = meta + [
        make_user("c", "妈妈", deleted=True,
                  ts="2026-03-03T10:00:00", event_id="e5")]
    assert "妈妈" not in [u["name"] for u in identity.derive_roster(deleted)]


def test_catalog_latest_snapshot_wins():
    meta = [
        make_catalog("b", [{"id": "a", "label": "甲", "group": "must"}],
                     ts="2026-03-01T10:00:00", event_id="c1"),
        make_catalog("b", [{"id": "z", "label": "乙", "group": "bonus"}],
                     ts="2026-03-02T10:00:00", event_id="c2"),
    ]
    assert [it["id"] for it in identity.catalog_items(meta, "b")] == ["z"]
    assert identity.catalog_items(meta, "nobody") is None


# --- Store attribution -------------------------------------------------------

def test_direct_append_without_context_lands_on_me(tmpdir):
    app = _app(tmpdir)
    store = app.extensions["store"]
    store.append(make_reading("L", 120, 80))
    raw = logstore.read_raw(store.log_path)
    assert raw[0]["user"] == DEFAULT_USER


def test_request_scopes_writes_to_current_user(tmpdir):
    app = _app(tmpdir)
    client = app.test_client()
    bob = _create(client, "爸爸")

    client.post("/api/readings?user=" + bob["id"], data=json.dumps(
        {"arm": "L", "sys": 130, "dia": 90}), content_type="application/json")
    raw = logstore.read_raw(app.extensions["store"].log_path)
    reading = [e for e in raw if e["type"] == "reading"][0]
    assert reading["user"] == bob["id"]


# --- users API ---------------------------------------------------------------

def test_create_user_seeds_default_catalog(tmpdir):
    client = _app(tmpdir).test_client()
    resp = _post(client, "/api/users", {"name": "  爸爸  "})
    assert resp.status_code == 201
    user = resp.get_json()["user"]
    assert user["name"] == "爸爸" and user["builtin"] is False

    users = client.get("/api/users").get_json()["users"]
    assert [u["name"] for u in users] == ["我", "爸爸"]

    items = client.get("/api/checkin/items?user=" + user["id"]).get_json()["items"]
    assert len(items["must"]) + len(items["bonus"]) + len(items["weekly"]) == 12


def test_create_user_validation(tmpdir):
    client = _app(tmpdir).test_client()
    assert _post(client, "/api/users", {"name": ""}).status_code == 400
    assert _post(client, "/api/users", {"name": "   "}).status_code == 400
    assert _post(client, "/api/users", {"name": "名" * 21}).status_code == 400
    assert _post(client, "/api/users", {"name": "我"}).status_code == 400
    _create(client, "爸爸")
    assert _post(client, "/api/users", {"name": "爸爸"}).status_code == 400


def test_rename_and_soft_delete(tmpdir):
    client = _app(tmpdir).test_client()
    user = _create(client, "爸爸")

    resp = _post(client, "/api/users/%s/rename" % user["id"], {"name": "老爸"})
    assert resp.status_code == 201
    names = [u["name"] for u in client.get("/api/users").get_json()["users"]]
    assert names == ["我", "老爸"]
    # Renaming to an existing name is rejected; so is renaming "me".
    assert _post(client, "/api/users/%s/rename" % user["id"],
                 {"name": "我"}).status_code == 400
    assert _post(client, "/api/users/me/rename", {"name": "x"}).status_code == 400
    assert _post(client, "/api/users/nope/rename",
                 {"name": "x"}).status_code == 404

    assert client.delete("/api/users/me").status_code == 400
    assert client.delete("/api/users/nope").status_code == 404
    assert client.delete("/api/users/" + user["id"]).status_code == 201
    assert [u["name"] for u in client.get("/api/users").get_json()["users"]] == ["我"]


def test_unknown_current_user_falls_back_to_me(tmpdir):
    client = _app(tmpdir).test_client()
    body = client.get("/api/users?user=ghost").get_json()
    assert body["current"] == DEFAULT_USER


# --- data isolation ----------------------------------------------------------

def test_data_isolated_between_users(tmpdir):
    client = _app(tmpdir).test_client()
    client.post("/api/readings", data=json.dumps(
        {"arm": "L", "sys": 120, "dia": 80}), content_type="application/json")
    bob = _create(client, "爸爸")

    assert len(client.get("/api/log").get_json()["events"]) == 1
    assert client.get("/api/log?user=" + bob["id"]).get_json()["events"] == []

    # Bob records his own reading; the two views stay separate.
    client.post("/api/readings?user=" + bob["id"], data=json.dumps(
        {"arm": "R", "sys": 150, "dia": 95}), content_type="application/json")
    me_events = client.get("/api/log").get_json()["events"]
    bob_events = client.get("/api/log?user=" + bob["id"]).get_json()["events"]
    assert [e["sys"] for e in me_events] == [120]
    assert [e["sys"] for e in bob_events] == [150]

    # Switching back to me is unaffected.
    assert [e["sys"] for e in client.get("/api/log?user=me").get_json()["events"]] == [120]


def test_checkin_isolated_between_users(tmpdir):
    client = _app(tmpdir).test_client()
    bob = _create(client, "爸爸")

    resp = client.post("/api/checkin/toggle", data=json.dumps(
        {"item": "aerobic30", "done": True}), content_type="application/json")
    assert resp.status_code == 201

    bob_status = client.get("/api/checkin?user=" + bob["id"]).get_json()["status"]
    assert bob_status["done"] == []
    assert bob_status["score"] == 0 and bob_status["streak"] == 0

    # Bob's catalog is a separate copy: deleting an item never touches "me".
    assert client.delete("/api/checkin/items/aerobic30?user=" + bob["id"]).status_code == 201
    bob_ids = [it["id"] for group in client.get(
        "/api/checkin/items?user=" + bob["id"]).get_json()["items"].values()
        for it in group]
    me_ids = [it["id"] for group in client.get(
        "/api/checkin/items").get_json()["items"].values() for it in group]
    assert "aerobic30" not in bob_ids
    assert "aerobic30" in me_ids
    # Bob can no longer toggle it; "me" still has the earlier check-in.
    assert client.post("/api/checkin/toggle?user=" + bob["id"], data=json.dumps(
        {"item": "aerobic30", "done": True}),
        content_type="application/json").status_code == 400
    assert client.get("/api/checkin").get_json()["status"]["done"] == ["aerobic30"]


def test_one_user_cannot_delete_anothers_record(tmpdir):
    client = _app(tmpdir).test_client()
    resp = client.post("/api/readings", data=json.dumps(
        {"arm": "L", "sys": 120, "dia": 80}), content_type="application/json")
    me_event = resp.get_json()["event"]
    bob = _create(client, "爸爸")

    assert client.delete("/api/log/%s?user=%s" % (me_event["id"], bob["id"])
                         ).status_code == 404
    # Still visible to its owner.
    assert len(client.get("/api/log").get_json()["events"]) == 1


def test_writes_rejected_when_readonly(tmpdir):
    log_path = tmpdir.join("bp-log.jsonl")
    with open(str(log_path), "w", encoding="utf-8") as fh:
        fh.write('{"schema": %d, "id": "future", "ts": "2026-03-05T12:00:00",'
                 ' "type": "user", "user_id": "me", "name": "x"}\n'
                 % (CURRENT_SCHEMA + 1))
    app = create_app(log_path=str(log_path),
                     sync_config_path=str(tmpdir.join("config.json")))
    client = app.test_client()
    assert _post(client, "/api/users", {"name": "爸爸"}).status_code == 409
    assert client.delete("/api/users/me").status_code == 409


def test_analysis_isolated_between_users(tmpdir):
    client = _app(tmpdir).test_client()
    client.post("/api/readings", data=json.dumps(
        {"arm": "L", "sys": 120, "dia": 80, "ts": "2026-03-05T07:00:00"}),
        content_type="application/json")
    bob = _create(client, "爸爸")

    me = client.get("/api/analysis/drilldown?date=2026-03-05").get_json()
    bob_view = client.get(
        "/api/analysis/drilldown?date=2026-03-05&user=" + bob["id"]).get_json()
    assert me["sessions"]
    assert bob_view["sessions"] == []


def test_checkin_history_calendar_note_isolated(tmpdir):
    client = _app(tmpdir).test_client()
    client.post("/api/checkin/toggle", data=json.dumps(
        {"item": "aerobic30", "done": True}), content_type="application/json")
    client.post("/api/checkin/note", data=json.dumps({"text": "我今天很好"}),
                content_type="application/json")
    bob = _create(client, "爸爸")

    assert client.get("/api/checkin/history?user=" + bob["id"]
                      ).get_json()["days"] == []
    assert client.get("/api/checkin/calendar?user=" + bob["id"]
                      ).get_json()["days"] == []
    assert client.get("/api/checkin?user=" + bob["id"]).get_json()["note"] == ""

    # Bob's own note never leaks back to "me".
    client.post("/api/checkin/note?user=" + bob["id"],
                data=json.dumps({"text": "爸爸的备注"}),
                content_type="application/json")
    assert client.get("/api/checkin").get_json()["note"] == "我今天很好"
    assert client.get("/api/checkin?user=" + bob["id"]).get_json()["note"] == "爸爸的备注"


def test_owner_delete_is_consistent_across_views(tmpdir):
    client = _app(tmpdir).test_client()
    resp = client.post("/api/readings", data=json.dumps(
        {"arm": "L", "sys": 120, "dia": 80}), content_type="application/json")
    event_id = resp.get_json()["event"]["id"]
    bob = _create(client, "爸爸")

    assert client.delete("/api/log/" + event_id).status_code == 201
    assert client.get("/api/log").get_json()["events"] == []
    assert client.get("/api/log?user=" + bob["id"]).get_json()["events"] == []


def test_full_cross_user_flow(tmpdir):
    client = _app(tmpdir).test_client()
    # "我" records a reading, a check-in and a note.
    client.post("/api/readings", data=json.dumps(
        {"arm": "L", "sys": 120, "dia": 80}), content_type="application/json")
    client.post("/api/checkin/toggle", data=json.dumps(
        {"item": "aerobic30", "done": True}), content_type="application/json")
    client.post("/api/checkin/note", data=json.dumps({"text": "我的备注"}),
                content_type="application/json")

    bob = _create(client, "爸爸")
    q = "?user=" + bob["id"]
    assert client.get("/api/log" + q).get_json()["events"] == []
    assert client.get("/api/checkin" + q).get_json()["status"]["done"] == []
    assert client.get("/api/checkin" + q).get_json()["note"] == ""

    # Bob records his own data under his own view.
    client.post("/api/readings" + q, data=json.dumps(
        {"arm": "R", "sys": 150, "dia": 95}), content_type="application/json")
    client.post("/api/checkin/toggle" + q, data=json.dumps(
        {"item": "potassium", "done": True}), content_type="application/json")
    bob_readings = [e for e in client.get("/api/log" + q).get_json()["events"]
                    if e["type"] == "reading"]
    assert [e["sys"] for e in bob_readings] == [150]
    assert client.get("/api/checkin" + q).get_json()["status"]["done"] == ["potassium"]

    # Switching back to "我" leaves everything intact and separate.
    me_readings = [e for e in client.get("/api/log").get_json()["events"]
                   if e["type"] == "reading"]
    assert [e["sys"] for e in me_readings] == [120]
    assert client.get("/api/checkin").get_json()["status"]["done"] == ["aerobic30"]
    assert client.get("/api/checkin").get_json()["note"] == "我的备注"


def test_legacy_events_upgrade_and_belong_to_me(tmpdir):
    log_path = tmpdir.join("bp-log.jsonl")
    with open(str(log_path), "w", encoding="utf-8") as fh:
        fh.write('{"schema": 1, "id": "r1", "ts": "2026-03-05T07:00:00",'
                 ' "type": "reading", "arm": "L", "sys": 120, "dia": 80}\n')
        fh.write('{"schema": 1, "id": "h1", "ts": "2026-03-05T12:00:00",'
                 ' "type": "habit", "done": ["aerobic30"]}\n')
    app = create_app(log_path=str(log_path),
                     config_path=str(tmpdir.join("data-config.json")),
                     sync_config_path=str(tmpdir.join("config.json")))
    client = app.test_client()

    events = client.get("/api/log").get_json()["events"]
    assert [e["id"] for e in events] == ["r1", "h1"]
    assert all(e["schema"] == CURRENT_SCHEMA for e in events)
    # Nothing is visible under a different user.
    bob = _create(client, "爸爸")
    assert client.get("/api/log?user=" + bob["id"]).get_json()["events"] == []


def test_sync_union_keeps_users_isolated(tmpdir):
    app = _app(tmpdir)
    client = app.test_client()
    bob = _create(client, "爸爸")
    client.post("/api/readings", data=json.dumps(
        {"arm": "L", "sys": 120, "dia": 80}), content_type="application/json")
    client.post("/api/readings?user=" + bob["id"], data=json.dumps(
        {"arm": "R", "sys": 130, "dia": 85}), content_type="application/json")

    # Simulate a round trip with another device: union an extra bob reading in.
    log_path = app.extensions["store"].log_path
    extra = make_reading("R", 140, 90, event_id="remote-bob")
    extra["user"] = bob["id"]
    merged, conflicts = logstore.merge_by_id(logstore.read_raw(log_path), [extra])
    assert conflicts == []
    logstore.write_log(log_path, merged)

    me_ids = [e["id"] for e in client.get("/api/log").get_json()["events"]
              if e["type"] == "reading"]
    bob_ids = [e["id"] for e in client.get(
        "/api/log?user=" + bob["id"]).get_json()["events"]
        if e["type"] == "reading"]
    assert "remote-bob" not in me_ids and len(me_ids) == 1
    assert "remote-bob" in bob_ids and len(bob_ids) == 2
    # The roster survives the union and isolation still holds.
    assert "爸爸" in [u["name"] for u in client.get("/api/users").get_json()["users"]]
