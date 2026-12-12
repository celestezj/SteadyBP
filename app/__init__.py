import datetime
import os

from flask import Flask, has_request_context, jsonify, render_template, request

from .core import events
from .core import identity
from .core import paths
from .core import logstore
from .core.config import load_config, load_sync_config
from .core.registry import discover


class Store(object):
    """Shared data-access facade handed to modules via ``app.extensions``.

    The current user is resolved per request from the ``user`` query parameter
    (unknown or absent falls back to the built-in ``me``). Reads are scoped to
    that user; writes are stamped with it so a client can never attribute a
    record to someone else. Outside a request context the current user is
    ``me``, which keeps direct ``store.append`` calls (tests, scripts) working.
    """

    def __init__(self, log_path, config_path, sync_config_path):
        self.log_path = log_path
        self.config_path = config_path
        self.sync_config_path = sync_config_path

    def current_user(self):
        if not has_request_context():
            return events.DEFAULT_USER
        requested = request.args.get("user")
        if not requested:
            return events.DEFAULT_USER
        return identity.resolve_active_user(self.meta_events(), requested)

    def meta_events(self):
        return logstore.read_meta(self.log_path)

    def read(self):
        return logstore.read_log(self.log_path, user=self.current_user())

    def _bump_meta_ts(self, event):
        """Keep a user's roster/catalog events strictly increasing in time.

        ``(ts, id)`` decides the latest state. Two edits within the same second
        would otherwise tie and be resolved by a random id, so a later edit
        could lose to an earlier one. Bumping by one second preserves the
        deterministic cross-device rule while making same-device edits ordered.
        """
        etype = event.get("type")
        uid = event.get("user_id")
        latest = None
        for ev in self.meta_events():
            if ev.get("type") != etype or ev.get("user_id") != uid:
                continue
            ts = ev.get("ts")
            if isinstance(ts, str) and (latest is None or ts > latest):
                latest = ts
        ts = event.get("ts")
        if latest and isinstance(ts, str) and ts <= latest:
            try:
                bumped = datetime.datetime.strptime(
                    latest, "%Y-%m-%dT%H:%M:%S") + datetime.timedelta(seconds=1)
                event["ts"] = bumped.strftime("%Y-%m-%dT%H:%M:%S")
            except ValueError:
                pass
        return event

    def append(self, event):
        event = dict(event)
        # Server-side attribution: never trust a client-supplied owner.
        if event.get("type") in events.DATA_EVENT_TYPES:
            event["user"] = self.current_user()
        elif event.get("type") in events.META_EVENT_TYPES:
            event = self._bump_meta_ts(event)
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
