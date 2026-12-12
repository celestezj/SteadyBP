from app.core.registry import discover


def test_discovers_capability_modules():
    registry = discover()
    ids = sorted(m["id"] for m in registry.modules)
    assert ids == ["analysis", "checkin", "data_log", "sync", "users"]


def test_frontend_manifests_shape():
    registry = discover()
    manifests = registry.frontend_manifests()
    # The users module is backend-only (no nav tab); it is not sent to the shell.
    assert len(manifests) == 4
    assert "users" not in [m["id"] for m in manifests]
    for manifest in manifests:
        assert "id" in manifest
        assert manifest["nav"] is not None
        assert "event_types" in manifest


def test_event_types_union():
    registry = discover()
    types = registry.event_types()
    assert "reading" in types and "habit" in types and "body" in types
