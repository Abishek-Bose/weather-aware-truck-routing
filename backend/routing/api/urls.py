from django.urls import path

from . import views

urlpatterns = [
    path("health", views.health, name="health"),
    path("plan", views.PlanView.as_view(), name="plan"),
    path("heatmap", views.HeatmapView.as_view(), name="heatmap"),
    path("geocode", views.GeocodeView.as_view(), name="geocode"),
]
