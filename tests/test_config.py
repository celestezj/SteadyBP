from app.core.config import load_config, default_config


def test_defaults_load():
    cfg = load_config(None)
    assert cfg["caliber_version"] == 1
    assert cfg["cluster"]["bio_day_start_hour"] == 5
    assert cfg["cluster"]["max_k"] == 4
    assert cfg["periods"]["early"] == "05:00"
    assert cfg["reference_lines"]["sys"] == [130, 140]


def test_defaults_are_isolated():
    cfg = load_config(None)
    cfg["cluster"]["penalty"] = 1.0
    cfg2 = load_config(None)
    assert cfg2["cluster"]["penalty"] == 2000.0


def test_config_independent_of_log():
    # Loading config must not require or mutate any data log.
    a = default_config()
    b = load_config(None)
    assert a == b
