from app.core.registry import discover


def test_discovers_four_capability_modules():
    registry = discover()
    ids = sorted(m["id"] for m in registry.modules)
    assert ids == ["analysis", "checkin", "data_log", "sync"]


def test_frontend_manifests_shape():
    registry = discover()
    manifests = registry.frontend_manifests()
    assert len(manifests) == 4
    for manifest in manifests:
        assert "id" in manifest
        assert "nav" in manifest
        assert "event_types" in manifest


def test_event_types_union():
    registry = discover()
    types = registry.event_types()
    assert "reading" in types and "habit" in types and "body" in types
