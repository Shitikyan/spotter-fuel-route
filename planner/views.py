from urllib.parse import urlencode

from django.shortcuts import render
from django.urls import reverse
from django.views import View
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import ErrorResponseSerializer, RoutePlanResponseSerializer, RouteRequestSerializer
from .services.exceptions import PlannerError
from .services.planner import plan_trip


def _error(exc: PlannerError) -> Response:
    error = {'code': exc.code, 'message': str(exc)}
    if exc.field:
        error['field'] = exc.field
    return Response({'error': error}, status=exc.status_code)


_ERROR = ErrorResponseSerializer
_RESPONSES = {
    200: RoutePlanResponseSerializer,
    400: OpenApiResponse(_ERROR, description='Invalid input: `validation_error`, `location_not_found`, '
                                             '`location_outside_usa` or `same_location`',
                         examples=[
                             OpenApiExample('Outside the USA', value={'error': {
                                 'code': 'location_outside_usa', 'field': 'start',
                                 'message': '"Toronto, ON" is outside the USA. Start and finish must be in the USA.'}}),
                             OpenApiExample('Validation error', value={'error': {
                                 'code': 'validation_error', 'field': 'finish',
                                 'message': 'finish: Finish must be different from start.',
                                 'fields': {'finish': ['Finish must be different from start.']}}}),
                         ]),
    422: OpenApiResponse(_ERROR, description='`no_route_found`, or `infeasible_trip` (a stretch longer '
                                             'than the 500-mile range has no fuel station)'),
    502: OpenApiResponse(_ERROR, description='`routing_unavailable`: the routing provider failed'),
}
_SUCCESS_EXAMPLE = OpenApiExample(
    'Chicago to Denver (abridged)', response_only=True, status_codes=['200'],
    value={
        'map_url': 'https://spotter.shitikyan.com/api/v1/route/map/?start=Chicago%2C+IL&finish=Denver%2C+CO',
        'start': {'query': 'Chicago, IL', 'label': 'Chicago, IL', 'lat': 41.85003, 'lon': -87.65005,
                  'resolved_by': 'gazetteer'},
        'finish': {'query': 'Denver, CO', 'label': 'Denver, CO', 'lat': 39.73915, 'lon': -104.9847,
                   'resolved_by': 'gazetteer'},
        'vehicle': {'max_range_miles': 500.0, 'mpg': 10.0, 'tank_gallons': 50.0, 'start_fuel_percent': 0.0},
        'optimization': {'objective': 'minimize fuel cost + stop_cost_usd per stop', 'stop_cost_usd': 5.0},
        'route': {'distance_miles': 1004.8, 'duration_hours': 17.81},
        'fuel_stops': [{
            'stop_number': 1,
            'station': {'opis_id': 72438, 'name': 'QUIKTRIP #7208', 'address': 'I-290 EXIT 18A',
                        'city': 'Bellwood', 'state': 'IL', 'lat': 41.88142, 'lon': -87.88312},
            'route_mile': 13.7, 'distance_from_route_miles': 0.8, 'price_per_gallon': 3.079,
            'gallons': 30.78, 'cost': 94.76, 'fuel_on_arrival_gallons': 0.13, 'fuel_on_departure_gallons': 30.91,
        }],
        'summary': {'total_fuel_cost_usd': 298.63, 'total_gallons_used': 100.48,
                    'gallons_purchased_at_stops': 98.98, 'number_of_stops': 3, 'average_price_paid': 2.972,
                    'stations_considered': 158, 'average_price_on_route': 3.376,
                    'savings_vs_average_price_usd': 40.63},
        'meta': {'routing_api_calls': 1, 'cached': False, 'routing_ms': 228.8, 'compute_ms': 262.4,
                 'assumptions': ['Vehicle range 500 mi at 10 MPG (50 gal tank).']},
    },
)


class RoutePlanView(APIView):
    """Plan a trip: route + cheapest fuel stops + total fuel cost.

    GET  /api/v1/route/?start=Chicago, IL&finish=Denver, CO
    POST /api/v1/route/  {"start": "Chicago, IL", "finish": "Denver, CO"}
    """

    @extend_schema(
        operation_id='plan_route',
        summary='Plan a route with optimal fuel stops (query parameters)',
        description='Returns the route, the most cost-effective fuel stops (500 mi range, 10 MPG) and the '
                    'total fuel cost. Makes at most **one** routing API call; repeated trips are served '
                    'from cache with zero calls.',
        parameters=[RouteRequestSerializer],
        responses=_RESPONSES,
        examples=[_SUCCESS_EXAMPLE],
        tags=['Route planning'],
    )
    def get(self, request):
        return self._plan(request, request.query_params)

    @extend_schema(
        operation_id='plan_route_post',
        summary='Plan a route with optimal fuel stops (JSON body)',
        description='Same as GET, with the parameters in a JSON body.',
        request=RouteRequestSerializer,
        responses=_RESPONSES,
        examples=[
            OpenApiExample('City names', value={'start': 'Chicago, IL', 'finish': 'Denver, CO'},
                           request_only=True),
            OpenApiExample('Coordinates, half tank, cheapest fuel',
                           value={'start': '25.7617,-80.1918', 'finish': '47.6062,-122.3321',
                                  'start_fuel_percent': 50, 'stop_cost_usd': 0, 'include_geometry': False},
                           request_only=True),
            _SUCCESS_EXAMPLE,
        ],
        tags=['Route planning'],
    )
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
            messages = [f'{field}: {msg}' for field, errs in serializer.errors.items() for msg in errs]
            return render(request, 'planner/map.html', {'error': ' '.join(messages)}, status=400)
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
