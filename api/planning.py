"""The one place a request becomes a plan; shared by the REST API and the HTML map page."""
from collections.abc import Mapping
from typing import Any

from planner.services.domain import PlanResult
from planner.services.planner import get_trip_planner

from .serializers import RouteRequestSerializer


def plan_from_request(data: Mapping[str, Any]) -> tuple[PlanResult, dict[str, Any]]:
    """Validate the inputs and plan the trip. Returns (result, validated params).

    Raises DRF ``ValidationError`` for bad input and ``PlannerError`` when no plan is
    possible; each caller turns those into its own kind of response (JSON or HTML).
    """
    serializer = RouteRequestSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    params = serializer.validated_data
    result = get_trip_planner().plan(params['start'], params['finish'],
                                     params['start_fuel_percent'], params['stop_cost_usd'])
    return result, params
