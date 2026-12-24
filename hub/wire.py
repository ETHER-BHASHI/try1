"""Builds the single WSGI app:  /  hub,  /es  ES app,  /pr  PR app."""
from __future__ import annotations

import importlib

from werkzeug.middleware.dispatcher import DispatcherMiddleware

from . import links as hublinks


def make_wsgi():
    from . import unify
    unify.prepare()                                    # one shared database (starts from the old PR database if there is one)
    from nkrc import db as pr_db
    pr_db.init_db()
    hublinks.init()
    es_mod = importlib.import_module("app")            # nkrc_es_system/app.py (runs its own db.init_db())
    for line in unify.import_legacy():                 # merge the old ES / hub databases once
        print("[database]", line)
    from nkrc.web.app import app as pr_app
    from .app import app as hub_app, es_banner, pr_banner
    es_mod.app.config["HUB_LINK"] = es_banner
    pr_app.config["HUB_LINK"] = pr_banner
    return DispatcherMiddleware(hub_app, {"/es": es_mod.app, "/pr": pr_app}), hub_app, es_mod.app, pr_app
