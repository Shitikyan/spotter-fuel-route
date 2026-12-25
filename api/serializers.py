import re

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from planner.services.gazetteer import normalize_place

from .geojson import feature_collection

_COORDS_RE = re.compile(r'^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$')
_ALLOWED_CHARS_RE = re.compile(r"^[\w\s,.'#&()/-]+$", re.UNICODE)

LOCATION_HELP = ('"City, ST" (e.g. "Dallas, TX"), "lat,lon" (e.g. "32.7767,-96.7970") '
                 'or a free-form US address. Must be in the USA.')


def _validate_location(value: str) -> str:
    value = ' '.join(value.split())
    if len(value) < 2:
        raise serializers.ValidationError('Enter a location, e.g. "Dallas, TX".')
    if not _ALLOWED_CHARS_RE.match(value):
        raise serializers.ValidationError('Location contains unsupported characters.')
    if m := _COORDS_RE.match(value):
        lat, lon = float(m.group(1)), float(m.group(2))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise serializers.ValidationError('Coordinates must be "lat,lon" with lat in [-90, 90] '
                                              'and lon in [-180, 180].')
    elif not re.search(r'[A-Za-z]', value):
        raise serializers.ValidationError('Use "City, ST" or "lat,lon".')
    return value


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=200, help_text=LOCATION_HELP)
    finish = serializers.CharField(max_length=200, help_text=LOCATION_HELP)
    start_fuel_percent = serializers.FloatField(
        required=False, default=0.0, min_value=0.0, max_value=100.0,
        help_text='Fuel already in the tank at the start, 0-100. Default 0 (start empty).')
    stop_cost_usd = serializers.FloatField(
        required=False, default=None, allow_null=True, min_value=0.0, max_value=1000.0,
        help_text='USD-equivalent cost of making one fuel stop (driver time). Default 5. '
                  '0 = cheapest fuel regardless of the number of stops.')
    include_geometry = serializers.BooleanField(
        required=False, default=True,
        help_text='Set false to omit the GeoJSON `map` (route line + markers) for a small response.')

    def validate_start(self, value):
        return _validate_location(value)

    def validate_finish(self, value):
        return _validate_location(value)

    def validate(self, attrs):
        if normalize_place(attrs['start']) == normalize_place(attrs['finish']):
            raise serializers.ValidationError({'finish': 'Finish must be different from start.'})
        return attrs


# --- Response: renders planner.services.domain objects -----------------------------------
# These serializers are the single definition of the response: they produce the JSON and
# the OpenAPI schema from the same code, so the docs cannot drift from the API.

class RoundedFloatField(serializers.FloatField):
    """Read-only float rounded for presentation (money and gallons at 2 dp, etc.)."""

    def __init__(self, decimals: int, **kwargs):
        self.decimals = decimals
        kwargs.setdefault('read_only', True)
        super().__init__(**kwargs)

    def to_representation(self, value):
        # The tiny epsilon keeps 2.675 -> 2.68 (binary floats round half-down otherwise).
        return None if value is None else round(float(value) + 1e-9, self.decimals)


class LocationSerializer(serializers.Serializer):
    query = serializers.CharField(help_text='The input as sent')
    label = serializers.CharField(help_text='Resolved place name')
    lat = RoundedFloatField(6)
    lon = RoundedFloatField(6)
    resolved_by = serializers.ChoiceField(source='source', choices=['coordinates', 'gazetteer', 'nominatim'])


class VehicleSerializer(serializers.Serializer):
    max_range_miles = serializers.FloatField()
    mpg = serializers.FloatField()
    tank_gallons = serializers.FloatField()
    start_fuel_percent = serializers.FloatField()


class OptimizationSerializer(serializers.Serializer):
    objective = serializers.CharField()
    stop_cost_usd = serializers.FloatField()


class RouteInfoSerializer(serializers.Serializer):
    distance_miles = RoundedFloatField(1)
    duration_hours = RoundedFloatField(2)


class StationSerializer(serializers.Serializer):
    opis_id = serializers.IntegerField()
    name = serializers.CharField()
    address = serializers.CharField()
    city = serializers.CharField()
    state = serializers.CharField()
    lat = serializers.FloatField()
    lon = serializers.FloatField()


class FuelStopSerializer(serializers.Serializer):
    stop_number = serializers.IntegerField()
    station = StationSerializer()
    route_mile = RoundedFloatField(1, help_text='Distance from the start along the route')
    distance_from_route_miles = RoundedFloatField(
        1, source='offset_miles', help_text="Straight-line distance from the route to the station's town centre")
    detour_miles = RoundedFloatField(
        1, help_text='Extra miles driven to reach the station and return to the route (fuel included in cost)')
    highway = serializers.CharField(
        allow_null=True, help_text='Set when the station is at an exit of the highway the route is on '
                                   '(snapped onto the route), e.g. "I-80"')
    lat = RoundedFloatField(5, help_text='Map position: on the route if snapped, else the town centre')
    lon = RoundedFloatField(5)
    price_per_gallon = RoundedFloatField(3)
    gallons = RoundedFloatField(2, help_text='Gallons bought at this stop')
    cost = RoundedFloatField(2, help_text='USD spent at this stop')
    fuel_on_arrival_gallons = RoundedFloatField(2)
    fuel_on_departure_gallons = RoundedFloatField(2)


class SummarySerializer(serializers.Serializer):
    total_fuel_cost_usd = RoundedFloatField(2, help_text='Total money spent on fuel for the trip')
    total_gallons_used = RoundedFloatField(2, help_text='(route distance + detours) / MPG')
    detour_miles = RoundedFloatField(1, help_text='Extra miles driven to reach the fuel stops')
    gallons_purchased_at_stops = RoundedFloatField(2)
    number_of_stops = serializers.IntegerField()
    average_price_paid = RoundedFloatField(3, allow_null=True)
    stations_considered = serializers.IntegerField(help_text='Stations within reach of the route')
    average_price_on_route = RoundedFloatField(3, allow_null=True)
    savings_vs_average_price_usd = RoundedFloatField(2, allow_null=True)


class MetaSerializer(serializers.Serializer):
    routing_api_calls = serializers.IntegerField(help_text='Calls made to the routing API (0 when cached)')
    cached = serializers.BooleanField()
    routing_ms = RoundedFloatField(1)
    compute_ms = RoundedFloatField(1)
    assumptions = serializers.ListField(source='plan.assumptions', child=serializers.CharField())


class RoutePlanResponseSerializer(serializers.Serializer):
    """Renders a ``PlanResult``. Context: ``map_url`` (str), ``include_geometry`` (bool)."""

    map_url = serializers.SerializerMethodField(help_text='Interactive map of this plan')
    start = LocationSerializer(source='plan.start')
    finish = LocationSerializer(source='plan.finish')
    vehicle = VehicleSerializer(source='plan.vehicle')
    optimization = OptimizationSerializer(source='plan')
    route = RouteInfoSerializer(source='plan')
    fuel_stops = FuelStopSerializer(source='plan.stops', many=True)
    summary = SummarySerializer(source='plan.summary')
    map = serializers.SerializerMethodField(
        help_text='GeoJSON FeatureCollection: route LineString, start, finish and fuel stops. '
                  'Omitted when include_geometry=false.')
    meta = MetaSerializer(source='*')

    def get_map_url(self, result) -> str:
        return self.context.get('map_url', '')

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_map(self, result):
        return feature_collection(result.plan)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self.context.get('include_geometry', True):
            data.pop('map')
        return data


class ErrorDetailSerializer(serializers.Serializer):
    code = serializers.CharField()
    message = serializers.CharField()
    field = serializers.CharField(required=False, help_text='Input the error refers to, if any')
    fields = serializers.DictField(child=serializers.ListField(child=serializers.CharField()),
                                   required=False, help_text='Per-field validation messages')


class ErrorResponseSerializer(serializers.Serializer):
    error = ErrorDetailSerializer()
