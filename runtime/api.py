"""Bearer-only service API. Browser sessions never authorize an agent."""

import re
from uuid import UUID

from django.http import HttpRequest, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from pydantic import ValidationError

from agents.services import AgentNotRunnableError
from runtime.models import Connection, Run
from runtime.schema import EVENT, Start, Usage
from runtime.services import Conflict, exchange


@csrf_exempt
@never_cache
@require_http_methods(["PUT", "GET", "POST"])
def endpoint(request: HttpRequest, trace: UUID) -> JsonResponse:
    """PUT starts, GET reads status, POST appends a decision or observation."""
    auth = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""))
    if not auth:
        return JsonResponse({"error": "unauthorized"}, status=401)
    try:
        message = None
        if request.method != "GET":
            body = request.read(32769)
            if request.content_type != "application/json" or len(body) > 32768:
                return JsonResponse({"error": "expected_json_under_32k"}, status=400)
            message = (
                Start.model_validate_json(body)
                if request.method == "PUT"
                else EVENT.validate_json(body)
            )
            if isinstance(message, Usage) and message.contains_credential(auth[1]):
                return JsonResponse({"error": "invalid_schema"}, status=400)
        return JsonResponse(exchange(auth[1], trace, message))
    except ValidationError:
        return JsonResponse({"error": "invalid_schema"}, status=400)
    except Connection.DoesNotExist:
        return JsonResponse({"error": "unauthorized"}, status=401)
    except AgentNotRunnableError:
        return JsonResponse({"error": "paused"}, status=403)
    except Run.DoesNotExist:
        return JsonResponse({"error": "unknown_run"}, status=404)
    except Conflict:
        return JsonResponse({"error": "step_conflict"}, status=409)
