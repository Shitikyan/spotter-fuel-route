"""
WSGI config for config project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/6.1/howto/deployment/wsgi/
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

application = get_wsgi_application()

# Warm the in-memory data (gazetteer ~1 s, station table) at startup, not on the first request.
from planner.services.gazetteer import get_gazetteer  # noqa: E402
from planner.services.stations import get_station_repository  # noqa: E402

try:
    get_gazetteer()
    get_station_repository()
finally:
    from django.db import connections  # noqa: E402

    connections.close_all()
