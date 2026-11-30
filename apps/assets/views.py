from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_GET

from apps.assets.forms import AssetForm
from apps.assets.models import Asset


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
            asset = form.save()
            return redirect("assets:detail", asset_id=asset.pk)
    else:
        form = AssetForm()
    return render(request, "assets/asset_form.html", {"form": form, "asset": None})


@require_http_methods(["GET", "POST"])
def asset_update(request: HttpRequest, asset_id) -> HttpResponse:
    asset = get_object_or_404(Asset, pk=asset_id)
    if request.method == "POST":
        form = AssetForm(request.POST, instance=asset)
        if form.is_valid():
            form.save()
            return redirect("assets:detail", asset_id=asset.pk)
    else:
        form = AssetForm(instance=asset)
    return render(request, "assets/asset_form.html", {"form": form, "asset": asset})


@require_GET
def asset_qr(request: HttpRequest, asset_id) -> HttpResponse:
    import segno

    asset = get_object_or_404(Asset, pk=asset_id)
    profile_path = reverse("assets:detail", kwargs={"asset_id": asset.pk})
    profile_url = request.build_absolute_uri(profile_path)
    qr = segno.make_qr(profile_url)
    return HttpResponse(qr.svg_inline(scale=4), content_type="image/svg+xml")
