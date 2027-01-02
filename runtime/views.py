"""Company administrators provision agents and review blocked work."""

import contextlib
import json
from typing import Any
from uuid import UUID

from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.exceptions import ValidationError as FormError
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Q, QuerySet
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.decorators import method_decorator
from django.utils.translation import gettext
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.generic import ListView
from pydantic import ValidationError
from redis.exceptions import RedisError

from accounts.models import User
from accounts.views import CompanyMixin
from agents.models import Agent
from agents.services import AgentNotRunnableError
from runtime.dashboard import dashboard
from runtime.forms import PriceForm
from runtime.models import Connection, ModelPrice, Run
from runtime.pricing import LEGACY, add_price, confirm_free, conflicts, resolve_conflict
from runtime.schema import Policy
from runtime.services import Conflict, configure, history, respond


@method_decorator(never_cache, name="dispatch")
class Settings(CompanyMixin, View):
    """Rotate or revoke an agent key and set its tool and usage limits."""

    model = Agent

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Show only whether a credential exists."""
        return self._page(request, get_object_or_404(self.get_queryset(), pk=pk))

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Validate a policy before replacing the active one."""
        agent = get_object_or_404(self.get_queryset(), pk=pk)
        action = request.POST.get("action", "")
        raw = request.POST.get("policy", "")
        if not isinstance(request.user, User):
            raise PermissionDenied
        try:
            if len(raw) > 32768:
                raise Conflict
            policy = Policy.model_validate_json(raw) if action == "policy" else None
            key = configure(
                agent,
                request.user,
                action,
                policy,
                default_provider=request.POST.get("default_provider"),
                service_tier=request.POST.get("service_tier"),
            )
        except (ValidationError, Conflict):
            return self._page(request, agent, error=True)
        if not key:
            return redirect("runtime-settings", pk=pk)
        return self._page(request, agent, secret=key)

    def _page(self, request: HttpRequest, agent: Agent, **extra: Any) -> HttpResponse:
        link = Connection.objects.filter(agent=agent).first()
        data = link.policy.copy() if link else Policy().model_dump(mode="json")
        data.pop("prices", None)
        return render(
            request,
            "runtime/settings.html",
            {
                "agent": agent,
                "connected": link and link.digest is not None,
                "policy": json.dumps(data, indent=2),
                "default_provider": link.default_provider if link else "",
                "service_tier": link.service_tier if link else Connection.ServiceTier.UNKNOWN,
                "conflict": conflicts(self.company)
                .filter(provider=f"{LEGACY}/{agent.pk}")
                .exists(),
                "view": self,
                **extra,
            },
            status=400 if extra.get("error") else 200,
        )


@method_decorator(never_cache, name="dispatch")
class Prices(CompanyMixin, View):
    """Company admins see shared rates and their own history and overrides."""

    def get(self, request: HttpRequest) -> HttpResponse:
        """Show price history without exposing another company's overrides."""
        return self._page(request, PriceForm())

    def post(self, request: HttpRequest) -> HttpResponse:
        """Create an override, confirm a free version or resolve a migrated rate."""
        if not isinstance(request.user, User):
            raise PermissionDenied
        form = PriceForm(request.POST)
        try:
            if "resolve" in request.POST:
                resolve_conflict(self.company, request.user, int(request.POST["resolve"]))
            elif "confirm_free" in request.POST:
                confirm_free(self.company, request.user, int(request.POST["confirm_free"]))
            elif form.is_valid():
                add_price(self.company, request.user, ModelPrice(**form.cleaned_data))
            else:
                return self._page(request, form, 400)
        except (ModelPrice.DoesNotExist, ValueError, OverflowError):
            return HttpResponse(status=404)
        except (IntegrityError, FormError):
            form.add_error(None, gettext("Price dates conflict. Check the existing versions."))
            return self._page(request, form, 409)
        return redirect("runtime-prices")

    def _page(self, request: HttpRequest, form: PriceForm, status: int = 200) -> HttpResponse:
        prices = ModelPrice.objects.filter(Q(company=self.company) | Q(company__isnull=True))
        query = request.GET.get("q", "").strip()
        if query:
            prices = prices.filter(Q(model__icontains=query) | Q(provider__icontains=query))
        pages = Paginator(prices.order_by("provider", "model", "-effective_from", "pk"), 50)
        exceptions = list(conflicts(self.company))
        agents = Agent.objects.filter(
            company=self.company,
            pk__in=[p.provider.removeprefix(f"{LEGACY}/") for p in exceptions],
        )
        names = {f"{LEGACY}/{pk}": name for pk, name in agents.values_list("pk", "name")}
        return render(
            request,
            "runtime/prices.html",
            {
                "view": self,
                "form": form,
                "conflicts": [(p, names.get(p.provider, "")) for p in exceptions],
                "confirmed_free_ids": prices.filter(confirmed_free_for=self.company).values_list(
                    "pk", flat=True
                ),
                "page": pages.get_page(request.GET.get("page")),
                "query": query,
            },
            status=status,
        )


@method_decorator(never_cache, name="dispatch")
class Dashboard(CompanyMixin, View):
    """Show current activity to the same company admins as the run list."""

    def get(self, request: HttpRequest) -> HttpResponse:
        """Render a read-only snapshot."""
        return render(request, "runtime/dashboard.html", dashboard(self.company))


@method_decorator(never_cache, name="dispatch")
class Runs(CompanyMixin, ListView[Run]):
    """Newest activity first, including a filter for the human inbox."""

    model = Run
    paginate_by = 50
    template_name = "runtime/runs.html"

    def get_queryset(self) -> QuerySet[Run]:
        """Only this company's traces."""
        rows = super().get_queryset().select_related("agent").order_by("-updated_at")
        if self.request.GET.get("waiting"):
            rows = rows.filter(status="waiting")
        if query := self.request.GET.get("q", "").strip():
            try:
                rows = rows.filter(trace=UUID(query))
            except ValueError:
                rows = rows.none()
        return rows


def _timeline(run: Run) -> list[dict[str, Any]]:
    # Cache only the safe presentation, never permissions or feedback delivery.
    key = f"timeline:{run.company_id}:{run.pk}:{run.updated_at.isoformat()}"
    try:
        rows = cache.get(key)
        if rows is not None:
            return list(rows)
    except RedisError:
        pass
    rows = [
        {
            "at": e.created_at,
            "action": e.action,
            "actor": e.actor_id,
            "fields": {
                k: v
                for k, v in e.changes.items()
                if k not in {"kind", "fingerprint", "note"} and v != []
            },
        }
        for e in history(run)
    ]
    with contextlib.suppress(RedisError):
        cache.set(key, rows, timeout=60)
    return list(rows)


@method_decorator(never_cache, name="dispatch")
class Detail(CompanyMixin, View):
    """Inspect a run and send scoped feedback to its connector."""

    model = Run

    def get(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Fetch fresh state even when Redis holds a timeline."""
        run = get_object_or_404(self.get_queryset(), pk=pk)
        return render(
            request, "runtime/detail.html", {"run": run, "events": _timeline(run), "view": self}
        )

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        """Reject duplicate decisions and stale browser tabs."""
        run = get_object_or_404(self.get_queryset(), pk=pk)
        if not isinstance(request.user, User):
            raise PermissionDenied
        try:
            respond(
                run,
                request.user,
                request.POST.get("step", ""),
                request.POST.get("choice", ""),
                request.POST.get("note", "").strip(),
            )
        except (Conflict, AgentNotRunnableError):
            return HttpResponse(
                gettext("The pending step or permission changed. Reload the run."), status=409
            )
        return redirect("runtime-detail", pk=pk)
