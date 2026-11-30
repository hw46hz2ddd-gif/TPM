from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET


@csrf_exempt
@require_GET
def healthz(request: HttpRequest) -> JsonResponse:
    """Report process liveness without checking external dependencies."""
    return JsonResponse({"status": "ok"})
