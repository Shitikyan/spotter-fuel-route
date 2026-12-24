import json
from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from django.views import View
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import RouteRequestSerializer
from .services.exceptions import PlannerError
from .services.planner import plan_trip


def _error(exc: PlannerError) -> Response:
    return Response({'error': {'code': exc.code, 'message': str(exc)}}, status=exc.status_code)


class RoutePlanView(APIView):
    """Plan a trip: route + cheapest fuel stops + total fuel cost.

    GET  /api/v1/route/?start=Chicago, IL&finish=Denver, CO
    POST /api/v1/route/  {"start": "Chicago, IL", "finish": "Denver, CO"}
    """

    def get(self, request):
        return self._plan(request, request.query_params)

    def post(self, request):
        return self._plan(request, request.data)

    def _plan(self, request, data):
        serializer = RouteRequestSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        params = serializer.validated_data
        try:
            plan = plan_trip(params['start'], params['finish'], params['start_fuel_percent'],
                             params['stop_cost_usd'], include_geometry=params['include_geometry'])
        except PlannerError as exc:
            return _error(exc)

        query = {'start': params['start'], 'finish': params['finish']}
        if params['start_fuel_percent']:
            query['start_fuel_percent'] = params['start_fuel_percent']
        if params['stop_cost_usd'] is not None:
            query['stop_cost_usd'] = params['stop_cost_usd']
        query = urlencode(query)
        map_url = request.build_absolute_uri(f"{reverse('route-map')}?{query}")
        return Response({'map_url': map_url, **plan})


class RouteMapView(View):
    """Same inputs as the API; renders the plan on an interactive Leaflet map.

    Reuses the cached plan from the API call, so it costs no extra routing request.
    """

    def get(self, request):
        serializer = RouteRequestSerializer(data=request.GET)
        if not serializer.is_valid():
            return render(request, 'planner/map.html', {'error': json.dumps(serializer.errors)}, status=400)
        params = serializer.validated_data
        try:
            plan = plan_trip(params['start'], params['finish'], params['start_fuel_percent'],
                             params['stop_cost_usd'])
        except PlannerError as exc:
            return render(request, 'planner/map.html', {'error': str(exc)}, status=exc.status_code)
        return render(request, 'planner/map.html', {'plan': plan})


EXAMPLE_TRIPS = [
    ('New York, NY', 'Los Angeles, CA'),
    ('Chicago, IL', 'Denver, CO'),
    ('Miami, FL', 'Seattle, WA'),
    ('Dallas, TX', 'Atlanta, GA'),
    ('Boston, MA', 'San Francisco, CA'),
]


class HomeView(View):
    """Landing page: a small form that opens the map, plus example trips and API usage."""

    def get(self, request):
        return render(request, 'planner/home.html', {'examples': EXAMPLE_TRIPS})
