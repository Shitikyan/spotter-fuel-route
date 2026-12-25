"""Liveness/readiness probe for Docker and uptime monitors: GET /healthz."""
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from planner.services.stations import get_station_repository


@require_GET
def healthz(request):
    stations = len(get_station_repository())
    ok = stations > 0
    return JsonResponse({'status': 'ok' if ok else 'degraded', 'stations': stations}, status=200 if ok else 503)
