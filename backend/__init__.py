import requests
from flask import Flask

from .routes import download, editor, favorite, media, search
from .services.download import _backfill_downloads


def create_app():
    app = Flask(__name__, static_folder=None)
    requests.packages.urllib3.disable_warnings()
    for module in (search, media, favorite, download, editor):
        app.register_blueprint(module.bp)
    _backfill_downloads()
    return app
