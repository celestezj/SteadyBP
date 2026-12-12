"""Module registry.

Each module declares a ``MANIFEST`` dict (id, name, nav, blueprint,
event_types, frontend entry). The core shell auto-discovers modules under
``app.modules`` and registers their Flask blueprints and frontend nav entries.
Directories without a ``MANIFEST`` are ignored.
"""

import importlib
import pkgutil


class ModuleRegistry(object):
    def __init__(self):
        self.modules = []

    def register(self, manifest):
        self.modules.append(manifest)

    def register_blueprints(self, app):
        for manifest in self.modules:
            blueprint = manifest.get("blueprint")
            if blueprint is not None:
                app.register_blueprint(blueprint, url_prefix=manifest.get("url_prefix", ""))

    def frontend_manifests(self):
        """Nav + chart renderer declarations consumed by the frontend shell.

        Backend-only modules (``nav`` is None, e.g. the user roster) are
        skipped: they have no tab and no chart of their own.
        """
        out = []
        for manifest in self.modules:
            if manifest.get("nav") is None:
                continue
            out.append({
                "id": manifest.get("id"),
                "name": manifest.get("name"),
                "nav": manifest.get("nav"),
                "event_types": manifest.get("event_types", []),
                "charts": manifest.get("charts", []),
            })
        return out

    def event_types(self):
        types = set()
        for manifest in self.modules:
            types.update(manifest.get("event_types", []))
        return sorted(types)


def discover(package="app.modules"):
    registry = ModuleRegistry()
    pkg = importlib.import_module(package)
    for _, name, _ in pkgutil.iter_modules(pkg.__path__):
        module = importlib.import_module(package + "." + name)
        manifest = getattr(module, "MANIFEST", None)
        if manifest:
            registry.register(manifest)
    return registry
