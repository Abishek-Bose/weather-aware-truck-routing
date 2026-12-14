import logging
import uuid

from django.core.cache import cache
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from routing.clients import routing_client
from routing.clients.routing_client import NoRouteError, Place, RoutingError
from routing.models import PlanSnapshot
from routing.services.demo import DEMO_DESTINATION, DEMO_ORIGIN, demo_providers
from routing.services.heatmap import build_heatmap
from routing.services.plan_pipeline import PlanInput, build_plan

from .errors import SERVER_ERROR_MESSAGE
from .serializers import PlanRequestSerializer, flatten_errors

logger = logging.getLogger(__name__)

MIN_GEOCODE_CHARS = 3
MAX_GEOCODE_RESULTS = 5
HEATMAP_CACHE_SECONDS = 30 * 60


@api_view(["GET"])
def health(request):
    return Response({"status": "ok"})


def _error(message: str, http_status: int, fields: dict | None = None) -> Response:
    body: dict = {"error": message}
    if fields is not None:
        body["fields"] = fields
    return Response(body, status=http_status)


class PlanView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "plan"

    def post(self, request):
        serializer = PlanRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return _error(
                "Check the highlighted fields",
                status.HTTP_400_BAD_REQUEST,
                flatten_errors(serializer.errors),
            )
        data = serializer.validated_data
        demo = data["demo"]
        inp = PlanInput(
            # The demo trip is fixed: the places the client sent are ignored.
            origin=DEMO_ORIGIN if demo else Place(**data["origin"]),
            destination=DEMO_DESTINATION if demo else Place(**data["destination"]),
            departure_utc=data["departure_utc"],
            load_lb=data["load_lb"],
            interval_mi=data["interval_mi"],
        )
        try:
            if demo:
                providers = demo_providers(inp.departure_utc)
                plan = build_plan(
                    inp,
                    fetch_routes=providers.fetch_routes,
                    fetch_hourly=providers.fetch_hourly,
                    demo=True,
                )
            else:
                plan = build_plan(inp)
        except NoRouteError:
            return _error(
                "No truck route found between these places", status.HTTP_422_UNPROCESSABLE_ENTITY
            )
        except RoutingError:
            return _error("Route service is unavailable, try again", status.HTTP_502_BAD_GATEWAY)
        except Exception:
            logger.exception("Plan failed")
            return _error(SERVER_ERROR_MESSAGE, status.HTTP_500_INTERNAL_SERVER_ERROR)
        return Response(plan)


class GeocodeView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "geocode"

    def get(self, request):
        query = request.query_params.get("q", "").strip()
        if len(query) < MIN_GEOCODE_CHARS:
            return Response([])
        try:
            places = routing_client.geocode(query)
        except RoutingError:
            return _error("Place search is unavailable, try again", status.HTTP_502_BAD_GATEWAY)
        return Response(
            [{"label": p.label, "lat": p.lat, "lon": p.lon} for p in places[:MAX_GEOCODE_RESULTS]]
        )


class HeatmapView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "heatmap"

    def get(self, request):
        try:
            plan_id = uuid.UUID(request.query_params.get("plan_id", ""))
        except ValueError:
            return _error("Plan not found", status.HTTP_404_NOT_FOUND)
        key = f"heatmap:{plan_id}"
        heatmap = cache.get(key)
        if heatmap is None:
            snapshot = PlanSnapshot.objects.filter(pk=plan_id).first()
            if snapshot is None:
                return _error("Plan not found", status.HTTP_404_NOT_FOUND)
            try:
                heatmap = build_heatmap(snapshot.response)
            except Exception:
                logger.exception("Heatmap failed")
                return _error(SERVER_ERROR_MESSAGE, status.HTTP_500_INTERNAL_SERVER_ERROR)
            if not heatmap["partial"]:
                cache.set(key, heatmap, HEATMAP_CACHE_SECONDS)
        return Response(heatmap)
