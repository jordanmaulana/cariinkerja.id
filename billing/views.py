from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from billing.consts import SubscriptionStatus
from billing.forms import PlanForm
from billing.models import Plan, Subscription
from billing.services import activate_subscription
from core.mixins import SuperuserRequiredMixin


class PlanListView(SuperuserRequiredMixin, View):
    def get(self, request):
        qs = Plan.objects.all().order_by("price")
        paginator = Paginator(qs, 25)
        plans = paginator.get_page(request.GET.get("page", 1))
        return render(request, "plans/list.html", {"plans": plans})


class PlanCreateView(SuperuserRequiredMixin, View):
    def get(self, request):
        return render(
            request,
            "plans/form.html",
            {"form": PlanForm(), "title": "New plan", "plan": None},
        )

    def post(self, request):
        form = PlanForm(request.POST)
        if not form.is_valid():
            return render(
                request,
                "plans/form.html",
                {"form": form, "title": "New plan", "plan": None},
            )
        plan = form.save()
        messages.success(request, f"Created plan: {plan.name}.")
        return redirect("plan_list")


class PlanUpdateView(SuperuserRequiredMixin, View):
    def get(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk)
        return render(
            request,
            "plans/form.html",
            {"form": PlanForm(instance=plan), "title": "Edit plan", "plan": plan},
        )

    def post(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk)
        form = PlanForm(request.POST, instance=plan)
        if not form.is_valid():
            return render(
                request,
                "plans/form.html",
                {"form": form, "title": "Edit plan", "plan": plan},
            )
        form.save()
        messages.success(request, f"Updated plan: {plan.name}.")
        return redirect("plan_list")


class PlanDeleteView(SuperuserRequiredMixin, View):
    def post(self, request, pk):
        plan = get_object_or_404(Plan, pk=pk)
        if plan.subscriptions.exists():
            messages.error(
                request,
                "Cannot delete plan with existing subscriptions. Deactivate instead.",
            )
            return redirect("plan_list")
        plan.delete()
        messages.success(request, "Plan deleted.")
        return redirect("plan_list")


class SubscriptionListView(SuperuserRequiredMixin, View):
    def get(self, request):
        selected_status = request.GET.get("status") or ""
        qs = Subscription.objects.select_related("plan", "profile").order_by(
            "-created_on"
        )
        if selected_status and selected_status in SubscriptionStatus.values:
            qs = qs.filter(status=selected_status)

        paginator = Paginator(qs, 20)
        subscriptions = paginator.get_page(request.GET.get("page", 1))

        counts_rows = Subscription.objects.values("status").annotate(count=Count("id"))
        counts_by_status = {row["status"]: row["count"] for row in counts_rows}
        status_tabs = [
            {"value": value, "label": label, "count": counts_by_status.get(value, 0)}
            for value, label in SubscriptionStatus.choices
        ]
        total_count = sum(counts_by_status.values())

        return render(
            request,
            "subscriptions/list.html",
            {
                "subscriptions": subscriptions,
                "status_tabs": status_tabs,
                "selected_status": selected_status,
                "total_count": total_count,
            },
        )


class SubscriptionDetailView(SuperuserRequiredMixin, View):
    def _get(self, pk):
        return get_object_or_404(
            Subscription.objects.select_related("plan", "profile"), pk=pk
        )

    def get(self, request, pk):
        sub = self._get(pk)
        return render(
            request,
            "subscriptions/detail.html",
            {"subscription": sub, "status_choices": SubscriptionStatus.choices},
        )

    def post(self, request, pk):
        sub = self._get(pk)
        action = request.POST.get("action", "")
        if action == "activate":
            if not sub.payment_provider:
                sub.payment_provider = "manual"
                sub.save(update_fields=["payment_provider", "updated_on"])
            # Same path as a paid webhook, so searches resume and crawls queue.
            if activate_subscription(sub):
                messages.success(request, "Subscription activated.")
            else:
                messages.info(request, "Subscription is already active.")
        elif action == "expire":
            sub.status = SubscriptionStatus.EXPIRED
            sub.save(update_fields=["status", "updated_on"])
            messages.success(request, "Subscription marked expired.")
        elif action == "cancel":
            sub.status = SubscriptionStatus.CANCELLED
            sub.save(update_fields=["status", "updated_on"])
            messages.success(request, "Subscription cancelled.")
        else:
            messages.error(request, "Unknown action.")
        return redirect("subscription_detail", pk=sub.pk)
