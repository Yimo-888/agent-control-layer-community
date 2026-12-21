"""The endpoint that Shopify calls for each order."""

from django.http import HttpRequest, HttpResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from intake.services import alert_due, read_order, valid_signature
from intake.tasks import handle_order, send_version_alert


@method_decorator(csrf_exempt, name="dispatch")
class OrderWebhook(View):
    """Receive an order webhook. There is no login; Shopify's signature is the check."""

    def post(self, request: HttpRequest) -> HttpResponse:
        """Check the signature, queue the order, and answer right away.

        401 with no body for a bad signature. 400 for a signed body that is not an order.
        A delivery with another API version than the pinned one also queues an alert.
        """
        headers = request.headers
        if not valid_signature(request.body, headers.get("X-Shopify-Hmac-Sha256", "")):
            return HttpResponse(status=401)
        try:
            order = read_order(request.body)
        except ValueError:
            return HttpResponse(status=400)
        handle_order.delay(headers.get("X-Shopify-Shop-Domain", ""), **order)
        version = headers.get("X-Shopify-API-Version", "")
        if alert_due(version):
            send_version_alert.delay(version)
        return HttpResponse()
