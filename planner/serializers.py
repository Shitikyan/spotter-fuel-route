from rest_framework import serializers


class RouteRequestSerializer(serializers.Serializer):
    start = serializers.CharField(max_length=200, help_text='"City, ST", "lat,lon" or a US address')
    finish = serializers.CharField(max_length=200, help_text='"City, ST", "lat,lon" or a US address')
    start_fuel_percent = serializers.FloatField(
        required=False, default=0.0, min_value=0.0, max_value=100.0,
        help_text='Fuel already in the tank at the start (0 = empty, default).')
    stop_cost_usd = serializers.FloatField(
        required=False, default=None, allow_null=True, min_value=0.0, max_value=1000.0,
        help_text='USD-equivalent cost of one fuel stop (default 5). 0 = purely cheapest fuel.')
    include_geometry = serializers.BooleanField(
        required=False, default=True, help_text='Set false to omit the GeoJSON map (route line + markers).')
