"""Application config: analysis caliber kept separate from the data log.

Cluster parameters, period boundaries and reference lines live here, each
carrying a caliber version, so historical results stay reproducible without
touching the event log.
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
    # Browsable address of the data repo, shown as a link on the sync page.
    # The git remote is only a fallback when this is missing.
    "sync": {"repo_url": "https://github.com/celestezj/SteadyBP-data"},
}


def default_config():
    return copy.deepcopy(DEFAULT_CONFIG)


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
