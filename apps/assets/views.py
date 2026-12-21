from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_GET

from apps.assets.forms import AssetForm, AssetImportForm, AssetUpdateForm
from apps.assets.models import Asset, AssetImportBatch


@require_GET
def asset_list(request: HttpRequest) -> HttpResponse:
    query = request.GET.get("q", "").strip()
    assets = Asset.objects.all()
    if query:
        assets = assets.filter(
            Q(asset_code__icontains=query)
            | Q(name__icontains=query)
            | Q(location__icontains=query)
        )
    return render(
        request,
        "assets/asset_list.html",
        {"assets": assets, "query": query},
    )


@require_GET
def asset_detail(request: HttpRequest, asset_id) -> HttpResponse:
    asset = get_object_or_404(Asset, pk=asset_id)
    return render(request, "assets/asset_detail.html", {"asset": asset})


@require_http_methods(["GET", "POST"])
def asset_create(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        form = AssetForm(request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    asset = form.save()
            except IntegrityError:
                form.add_error("asset_code", "设备编号已被其他操作占用，请修改后重试。")
            else:
                return redirect("assets:detail", asset_id=asset.pk)
    else:
        form = AssetForm()
    return render(request, "assets/asset_form.html", {"form": form, "asset": None})


@require_http_methods(["GET", "POST"])
def asset_update(request: HttpRequest, asset_id) -> HttpResponse:
    if request.method == "POST":
        data = request.POST
        with transaction.atomic():
            asset = get_object_or_404(Asset.objects.select_for_update(), pk=asset_id)
            form = AssetUpdateForm(data, instance=asset)
            if form.is_valid():
                try:
                    with transaction.atomic():
                        form.save()
                except IntegrityError:
                    form.add_error("asset_code", "设备编号已被其他操作占用，请修改后重试。")
                else:
                    return redirect("assets:detail", asset_id=asset.pk)
    else:
        asset = get_object_or_404(Asset, pk=asset_id)
        form = AssetUpdateForm(instance=asset)
    return render(request, "assets/asset_form.html", {"form": form, "asset": asset})


@require_GET
def asset_qr(request: HttpRequest, asset_id) -> HttpResponse:
    import segno

    asset = get_object_or_404(Asset, pk=asset_id)
    profile_path = reverse("assets:detail", kwargs={"asset_id": asset.pk})
    origin = settings.ASSET_PUBLIC_ORIGIN or request.build_absolute_uri("/").rstrip("/")
    profile_url = f"{origin}{profile_path}"
    qr = segno.make_qr(profile_url)
    return HttpResponse(qr.svg_inline(scale=4), content_type="image/svg+xml")


@require_http_methods(["GET", "POST"])
def asset_import(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        form = AssetImportForm(request.POST, request.FILES)
        if form.is_valid():
            from apps.assets.services.imports import import_asset_workbook

            uploaded_file = form.cleaned_data["workbook"]
            batch = import_asset_workbook(uploaded_file, filename=uploaded_file.name)
            return redirect("assets:import_batch", batch_id=batch.pk)
    else:
        form = AssetImportForm()
    return render(request, "assets/asset_import.html", {"form": form})


@require_GET
def asset_import_template(request: HttpRequest) -> HttpResponse:
    from apps.assets.services.imports import build_asset_template

    response = HttpResponse(
        build_asset_template(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="equipment-template.xlsx"'
    return response


@require_GET
def asset_import_batch(request: HttpRequest, batch_id) -> HttpResponse:
    batch = get_object_or_404(AssetImportBatch, pk=batch_id)
    return render(request, "assets/asset_import_batch.html", {"batch": batch})


@require_GET
def asset_import_report(request: HttpRequest, batch_id) -> HttpResponse:
    from apps.assets.services.imports import build_import_report

    batch = get_object_or_404(AssetImportBatch, pk=batch_id)
    response = HttpResponse(build_import_report(batch), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="import-report-{batch.pk}.csv"'
    return response
