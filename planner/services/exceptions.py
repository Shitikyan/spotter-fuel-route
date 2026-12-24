class PlannerError(Exception):
    """Base error for the planner; ``status_code`` maps it to an HTTP response."""

    status_code = 400
    code = 'planner_error'

    def __init__(self, message: str, field: str | None = None):
        super().__init__(message)
        self.field = field


class LocationNotFound(PlannerError):
    status_code = 400
    code = 'location_not_found'


class LocationOutsideUSA(PlannerError):
    status_code = 400
    code = 'location_outside_usa'


class RoutingUnavailable(PlannerError):
    status_code = 502
    code = 'routing_unavailable'


class NoRouteFound(PlannerError):
    status_code = 422
    code = 'no_route_found'


class InfeasibleTrip(PlannerError):
    """No combination of stations keeps the vehicle within its range."""

    status_code = 422
    code = 'infeasible_trip'


class SameLocation(PlannerError):
    status_code = 400
    code = 'same_location'
