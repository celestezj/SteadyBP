import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
LOG_PATH = os.path.join(DATA_DIR, "bp-log.jsonl")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
# Device-local sync remote, tracked by the code repo (an address, no secrets).
SYNC_CONFIG_PATH = os.path.join(PROJECT_ROOT, "config.json")
