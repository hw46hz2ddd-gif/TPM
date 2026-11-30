from django.urls import path

from apps.assets import views

app_name = "assets"

urlpatterns = [
    path("", views.asset_list, name="list"),
    path("new/", views.asset_create, name="create"),
    path("<uuid:asset_id>/", views.asset_detail, name="detail"),
    path("<uuid:asset_id>/edit/", views.asset_update, name="update"),
    path("<uuid:asset_id>/qr.svg", views.asset_qr, name="qr"),
]
