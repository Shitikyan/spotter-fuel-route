import re

from rest_framework import serializers

from .services.gazetteer import normalize_place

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


# --- Response shapes (used for the OpenAPI docs) -------------------------------------------

class LocationSerializer(serializers.Serializer):
    query = serializers.CharField(help_text='The input as sent')
    label = serializers.CharField(help_text='Resolved place name')
    lat = serializers.FloatField()
    lon = serializers.FloatField()
    resolved_by = serializers.ChoiceField(choices=['coordinates', 'gazetteer', 'nominatim'])


class VehicleSerializer(serializers.Serializer):
    max_range_miles = serializers.FloatField()
    mpg = serializers.FloatField()
    tank_gallons = serializers.FloatField()
    start_fuel_percent = serializers.FloatField()


class OptimizationSerializer(serializers.Serializer):
    objective = serializers.CharField()
    stop_cost_usd = serializers.FloatField()


class RouteInfoSerializer(serializers.Serializer):
    distance_miles = serializers.FloatField()
    duration_hours = serializers.FloatField()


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
    route_mile = serializers.FloatField(help_text='Distance from the start along the route')
    distance_from_route_miles = serializers.FloatField()
    price_per_gallon = serializers.FloatField()
    gallons = serializers.FloatField(help_text='Gallons bought at this stop')
    cost = serializers.FloatField(help_text='USD spent at this stop')
    fuel_on_arrival_gallons = serializers.FloatField()
    fuel_on_departure_gallons = serializers.FloatField()


class SummarySerializer(serializers.Serializer):
    total_fuel_cost_usd = serializers.FloatField(help_text='Total money spent on fuel for the trip')
    total_gallons_used = serializers.FloatField(help_text='distance / MPG')
    gallons_purchased_at_stops = serializers.FloatField()
    number_of_stops = serializers.IntegerField()
    average_price_paid = serializers.FloatField(allow_null=True)
    stations_considered = serializers.IntegerField(help_text='Stations within reach of the route')
    average_price_on_route = serializers.FloatField(allow_null=True)
    savings_vs_average_price_usd = serializers.FloatField(allow_null=True)


class MetaSerializer(serializers.Serializer):
    routing_api_calls = serializers.IntegerField(help_text='Calls made to the routing API (0 when cached)')
    cached = serializers.BooleanField()
    routing_ms = serializers.FloatField()
    compute_ms = serializers.FloatField()
    assumptions = serializers.ListField(child=serializers.CharField())


class RoutePlanResponseSerializer(serializers.Serializer):
    map_url = serializers.URLField(help_text='Interactive Leaflet map of this plan')
    start = LocationSerializer()
    finish = LocationSerializer()
    vehicle = VehicleSerializer()
    optimization = OptimizationSerializer()
    route = RouteInfoSerializer()
    fuel_stops = FuelStopSerializer(many=True)
    summary = SummarySerializer()
    map = serializers.JSONField(required=False,
                                help_text='GeoJSON FeatureCollection: route LineString, start, finish and stops')
    meta = MetaSerializer()


class ErrorDetailSerializer(serializers.Serializer):
    code = serializers.CharField()
    message = serializers.CharField()
    field = serializers.CharField(required=False, help_text='Input the error refers to, if any')
    fields = serializers.DictField(child=serializers.ListField(child=serializers.CharField()),
                                   required=False, help_text='Per-field validation messages')


class ErrorResponseSerializer(serializers.Serializer):
    error = ErrorDetailSerializer()
