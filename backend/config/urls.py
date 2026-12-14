from django.urls import include, path

handler404 = "routing.api.errors.not_found"
handler500 = "routing.api.errors.server_error"

urlpatterns = [
    path("api/", include("routing.api.urls")),
]
