import contextlib
from datetime import UTC, timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers

from routing.services.geo import haversine_mi

MAX_LOAD_LB = 80_000
INTERVALS_MI = (10, 25, 50)
DEPARTURE_PAST_LIMIT = timedelta(minutes=15)
DEPARTURE_FUTURE_LIMIT = timedelta(days=7)
MIN_TRIP_MI = 1.0


class StrictIntegerField(serializers.IntegerField):
    """A JSON integer only: no bools, decimals or strings."""

    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, int):
            self.fail("invalid")
        return super().to_internal_value(data)


class PlaceSerializer(serializers.Serializer):
    label = serializers.CharField(max_length=200)
    lat = serializers.FloatField(min_value=-90, max_value=90)
    lon = serializers.FloatField(min_value=-180, max_value=180)


class PlanRequestSerializer(serializers.Serializer):
    origin = PlaceSerializer()
    destination = PlaceSerializer()
    departure_utc = serializers.CharField()
    load_lb = StrictIntegerField(min_value=0, max_value=MAX_LOAD_LB)
    interval_mi = StrictIntegerField()
    demo = serializers.BooleanField(default=False)

    def validate_departure_utc(self, value):
        parsed = None
        with contextlib.suppress(ValueError):  # parse_datetime raises for impossible dates
            parsed = parse_datetime(value)
        if parsed is None:
            raise serializers.ValidationError("Use an ISO-8601 date and time.")
        if parsed.tzinfo is None:
            raise serializers.ValidationError("Include a time zone offset, for example Z.")
        parsed = parsed.astimezone(UTC)
        now = timezone.now()
        if not now - DEPARTURE_PAST_LIMIT <= parsed <= now + DEPARTURE_FUTURE_LIMIT:
            raise serializers.ValidationError(
                "Departure must be from 15 minutes ago to 7 days ahead."
            )
        return parsed

    def validate_interval_mi(self, value):
        if value not in INTERVALS_MI:
            raise serializers.ValidationError("Choose 10, 25 or 50 miles.")
        return value

    def validate(self, attrs):
        origin, destination = attrs["origin"], attrs["destination"]
        distance = haversine_mi(
            (origin["lat"], origin["lon"]), (destination["lat"], destination["lon"])
        )
        if distance < MIN_TRIP_MI:
            raise serializers.ValidationError(
                {"destination": ["Choose a destination at least 1 mile from the origin."]}
            )
        return attrs


def flatten_errors(errors: dict, prefix: str = "") -> dict[str, list[str]]:
    """Turn nested serializer errors into {"origin.lat": [messages]}."""
    flat: dict[str, list[str]] = {}
    for name, value in errors.items():
        key = f"{prefix}{name}"
        if isinstance(value, dict):
            flat.update(flatten_errors(value, f"{key}."))
        else:
            flat[key] = [str(message) for message in value]
    return flat
