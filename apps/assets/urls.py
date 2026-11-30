from django.urls import path

from apps.assets import views

app_name = "assets"

urlpatterns = [
    path("", views.asset_list, name="list"),
    path("new/", views.asset_create, name="create"),
    path("import/", views.asset_import, name="import"),
    path("import/template.xlsx", views.asset_import_template, name="template"),
    path("import/<uuid:batch_id>/", views.asset_import_batch, name="import_batch"),
    path("import/<uuid:batch_id>/report.csv", views.asset_import_report, name="import_report"),
    path("<uuid:asset_id>/", views.asset_detail, name="detail"),
    path("<uuid:asset_id>/edit/", views.asset_update, name="update"),
    path("<uuid:asset_id>/qr.svg", views.asset_qr, name="qr"),
]
