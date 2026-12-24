"""HTML pages: the home form and the interactive map. Both reuse the API's serializers."""
from django.shortcuts import render
from django.views import View

from api.serializers import RoutePlanResponseSerializer, RouteRequestSerializer
from planner.services.exceptions import PlannerError
from planner.services.planner import get_trip_planner

EXAMPLE_TRIPS = [
    ('New York, NY', 'Los Angeles, CA'),
    ('Chicago, IL', 'Denver, CO'),
    ('Miami, FL', 'Seattle, WA'),
    ('Dallas, TX', 'Atlanta, GA'),
    ('Boston, MA', 'San Francisco, CA'),
]


class HomeView(View):
    """Landing page: a form that opens the map, example trips and API pointers."""

    def get(self, request):
        return render(request, 'web/home.html', {'examples': EXAMPLE_TRIPS})


class RouteMapView(View):
    """Renders a plan on a Leaflet map. Same inputs as the API; reuses its cached plan,
    so opening the map after an API call costs no extra routing request."""

    def get(self, request):
        serializer = RouteRequestSerializer(data=request.GET)
        if not serializer.is_valid():
            messages = [f'{field}: {msg}' for field, errs in serializer.errors.items() for msg in errs]
            return render(request, 'web/map.html', {'error': ' '.join(messages)}, status=400)
        params = serializer.validated_data
        try:
            result = get_trip_planner().plan(params['start'], params['finish'],
                                             params['start_fuel_percent'], params['stop_cost_usd'])
        except PlannerError as exc:
            return render(request, 'web/map.html', {'error': str(exc)}, status=exc.status_code)
        plan = RoutePlanResponseSerializer(result).data
        return render(request, 'web/map.html', {'plan': plan})
