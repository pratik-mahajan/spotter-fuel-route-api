from django.urls import path

from routing.views import route_optimize_view

urlpatterns = [
    path("route/", route_optimize_view, name="route-optimize"),
]
