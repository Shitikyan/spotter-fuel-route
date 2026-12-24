import os
import sys
import threading

from django.apps import AppConfig


class PlannerConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'planner'

    def ready(self):
        # Load the gazetteer (~1s) and the station table in the background when serving,
        # so the first API request does not pay for it.
        serving = 'runserver' in sys.argv  # gunicorn warms up in config/wsgi.py
        if serving and os.environ.get('FUEL_PLANNER_WARMUP', '1') == '1':
            threading.Thread(target=_warm_up, name='planner-warmup', daemon=True).start()


def _warm_up():
    from django.db import connection

    from .services.gazetteer import get_gazetteer
    from .services.stations import get_station_repository

    try:
        get_gazetteer()
        get_station_repository()
    except Exception:  # pragma: no cover - warm-up is best effort (e.g. before migrate)
        pass
    finally:
        connection.close()
