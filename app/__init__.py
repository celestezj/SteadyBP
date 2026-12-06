import datetime
import os

from flask import Flask, jsonify, render_template

from .core import paths
from .core import logstore
from .core.config import load_config, load_sync_config
from .core.registry import discover


class Store(object):
    """Shared data-access facade handed to modules via ``app.extensions``."""

    def __init__(self, log_path, config_path, sync_config_path):
        self.log_path = log_path
        self.config_path = config_path
        self.sync_config_path = sync_config_path

    def read(self):
        return logstore.read_log(self.log_path)

    def append(self, event):
        logstore.append_event(self.log_path, event)

    def config(self):
        return load_config(self.config_path)

    def sync_config(self):
        return load_sync_config(self.sync_config_path)


def create_app(log_path=None, config_path=None, sync_config_path=None):
    root = paths.PROJECT_ROOT
    app = Flask(
        __name__,
        template_folder=os.path.join(root, "templates"),
        static_folder=os.path.join(root, "static"),
    )
    app.config["LOG_PATH"] = log_path or paths.LOG_PATH
    app.config["CONFIG_PATH"] = config_path or paths.CONFIG_PATH
    app.config["SYNC_CONFIG_PATH"] = sync_config_path or paths.SYNC_CONFIG_PATH
    # Same tracked file: it holds the sync remote and the check-in registry.
    app.config["PROJECT_CONFIG_PATH"] = app.config["SYNC_CONFIG_PATH"]
    app.config["PROJECT_ROOT"] = paths.PROJECT_ROOT
    # Local app: always revalidate static assets so JS/CSS edits show up.
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    app.extensions["store"] = Store(
        app.config["LOG_PATH"], app.config["CONFIG_PATH"],
        app.config["SYNC_CONFIG_PATH"])

    registry = discover()
    registry.register_blueprints(app)
    app.extensions["registry"] = registry

    @app.context_processor
    def _asset_version():
        # Cache-busting: a changed static file gets a new URL, so stale browser
        # copies can never mask a deploy. Evaluated on every render (cheap stat).
        latest = 0
        for base, _dirs, files in os.walk(app.static_folder):
            for name in files:
                try:
                    latest = max(latest, int(os.path.getmtime(os.path.join(base, name))))
                except OSError:
                    pass
        return {"asset_version": latest}

    @app.route("/")
    def index():
        return render_template("index.html", year=datetime.date.today().year)

    @app.route("/api/modules")
    def modules():
        return jsonify({"modules": registry.frontend_manifests()})

    return app
