"""REST endpoint: validate input -> TripPlanner -> render with the response serializer."""
from urllib.parse import urlencode

from django.urls import reverse
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from .planning import plan_from_request
from .schema import plan_route_get, plan_route_post
from .serializers import RoutePlanResponseSerializer


def map_query(params: dict) -> str:
    """Query string for the map page, carrying only the inputs that were actually set."""
    query = {'start': params['start'], 'finish': params['finish']}
    if params.get('start_fuel_percent'):
        query['start_fuel_percent'] = params['start_fuel_percent']
    if params.get('stop_cost_usd') is not None:
        query['stop_cost_usd'] = params['stop_cost_usd']
    return urlencode(query)


class RoutePlanThrottle(AnonRateThrottle):
    """Per-client-IP limit on planning requests (``DEFAULT_THROTTLE_RATES['route_plan']``)."""

    scope = 'route_plan'


class RoutePlanView(APIView):
    """Plan a trip: route + cheapest fuel stops + total fuel cost."""

    throttle_classes = [RoutePlanThrottle]

    @plan_route_get
    def get(self, request):
        return self._plan(request, request.query_params)

    @plan_route_post
    def post(self, request):
        return self._plan(request, request.data)

    def _plan(self, request, data):
        # Bad input and impossible trips raise; api.exception_handler renders every error.
        result, params = plan_from_request(data)
        map_url = request.build_absolute_uri(f"{reverse('route-map')}?{map_query(params)}")
        body = RoutePlanResponseSerializer(
            result, context={'map_url': map_url, 'include_geometry': params['include_geometry']}).data
        return Response(body)
