"""HTML pages: the home form and the interactive map. Both reuse the API's serializers."""
from django.shortcuts import render
from django.views import View
from rest_framework.exceptions import ValidationError

from api.planning import plan_from_request
from api.serializers import RoutePlanResponseSerializer
from planner.services.exceptions import PlannerError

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
        try:
            result, _ = plan_from_request(request.GET)
        except ValidationError as exc:
            messages = [f'{field}: {msg}' for field, errs in exc.detail.items() for msg in errs]
            return render(request, 'web/map.html', {'error': ' '.join(messages)}, status=400)
        except PlannerError as exc:
            return render(request, 'web/map.html', {'error': str(exc)}, status=exc.status_code)
        plan = RoutePlanResponseSerializer(result).data
        return render(request, 'web/map.html', {'plan': plan})
