"""OpenAPI documentation for the route endpoint (kept out of views.py to keep views short)."""
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema

from .serializers import ErrorResponseSerializer, RoutePlanResponseSerializer, RouteRequestSerializer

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
        'map_url': 'https://spotter.shitikyan.com/map/?start=Chicago%2C+IL&finish=Denver%2C+CO',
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
            'route_mile': 13.7, 'distance_from_route_miles': 0.8, 'detour_miles': 0.5, 'highway': 'I-290',
            'lat': 41.87043, 'lon': -87.8787, 'price_per_gallon': 3.079,
            'gallons': 18.9, 'cost': 58.19, 'fuel_on_arrival_gallons': 0.11, 'fuel_on_departure_gallons': 19.0,
        }],
        'summary': {'total_fuel_cost_usd': 293.92, 'total_gallons_used': 100.63, 'detour_miles': 1.5,
                    'gallons_purchased_at_stops': 99.13, 'number_of_stops': 3, 'average_price_paid': 2.921,
                    'stations_considered': 169, 'average_price_on_route': 3.364,
                    'savings_vs_average_price_usd': 44.59},
        'meta': {'routing_api_calls': 1, 'cached': False, 'routing_ms': 228.8, 'compute_ms': 262.4,
                 'assumptions': ['Vehicle range 500 mi at 10 MPG (50 gal tank).']},
    },
)

plan_route_get = extend_schema(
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

plan_route_post = extend_schema(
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
