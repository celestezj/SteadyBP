"""Application config split across two files.

``data/config.json`` holds the analysis caliber (cluster parameters, period
boundaries, reference lines, targets). It is versioned with the private data
repo, so every device analyses the log with the same parameters.

``config.json`` at the project root holds device-independent metadata tracked
by the code repo: the sync remote and the check-in item registry (every item
ever used, with stable ids and a deleted flag).
"""

import copy
import json
import os

DEFAULT_CONFIG = {
    "caliber_version": 1,
    # penalty is in squared-minute units: an extra segment is only accepted
    # when it reduces within-segment dispersion by more than this.
    "cluster": {"penalty": 2000.0, "max_k": 4, "bio_day_start_hour": 5},
    "periods": {
        "early": "05:00",
        "noon": "10:00",
        "afternoon": "14:00",
        "evening": "18:00",
    },
    "reference_lines": {"sys": [130, 140], "dia": [80, 90]},
    "targets": {"waist_lt": 90, "waist_goal": 85, "weight_drop": 2.0},
}

# No remote by default: it is configured on the sync page and stored in the
# tracked project-root config.json.
DEFAULT_SYNC_CONFIG = {
    "git_url": None,
    "branch": "main",
    "data_path": "bp-log.jsonl",
}


def default_config():
    return copy.deepcopy(DEFAULT_CONFIG)


def default_sync_config():
    return copy.deepcopy(DEFAULT_SYNC_CONFIG)


def _deep_merge(base, override):
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def load_config(path=None):
    cfg = default_config()
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            user = json.load(fh)
        _deep_merge(cfg, user)
    return cfg


def load_sync_config(path=None):
    cfg = default_sync_config()
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8") as fh:
            user = json.load(fh)
        if isinstance(user, dict):
            _deep_merge(cfg, user)
    return cfg
