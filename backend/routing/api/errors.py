from django.http import JsonResponse
from rest_framework.views import exception_handler as drf_exception_handler

# One plain message per HTTP status, so every error body is {"error": "..."}.
MESSAGES = {
    400: "The request body is not valid JSON",
    404: "Not found",
    405: "Method not allowed",
    415: "Send the request as JSON",
    429: "Too many requests, wait a minute and retry",
}
SERVER_ERROR_MESSAGE = "Something went wrong, try again"
DEFAULT_MESSAGE = "The request could not be completed"


def exception_handler(exc, context):
    """DRF's handler, with the {"detail": ...} body replaced by {"error": ...}."""
    response = drf_exception_handler(exc, context)
    if response is not None:
        response.data = {"error": MESSAGES.get(response.status_code, DEFAULT_MESSAGE)}
    return response


def not_found(request, exception):
    """Django's 404 for URLs that match no route, as JSON like every other API error."""
    return JsonResponse({"error": MESSAGES[404]}, status=404)


def server_error(request):
    """Django's 500 for errors outside a view's own handling, as JSON."""
    return JsonResponse({"error": SERVER_ERROR_MESSAGE}, status=500)
