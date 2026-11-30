"""Root URL configuration."""

from django.urls import include, path

from apps.core.views import healthz

urlpatterns = [
    path("healthz/", healthz, name="healthz"),
    path("assets/", include("apps.assets.urls")),
]
