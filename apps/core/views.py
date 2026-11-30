from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_GET


@require_GET
def healthz(request: HttpRequest) -> JsonResponse:
    """Report process liveness without checking external dependencies."""
    return JsonResponse({"status": "ok"})
