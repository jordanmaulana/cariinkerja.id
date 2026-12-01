import logging
import smtplib
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db.models import Count, Max, Q, Sum
from django.db.models.functions import TruncDate
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views import View

from assessment.models import Assessment
from billing.consts import SUB_PAID_STATUSES, SubscriptionStatus
from billing.models import Subscription
from core.dashboard_cache import (
    CHARTS_TTL,
    SHELL_TTL,
    TOP_PROFILES_TTL,
    charts_key,
    shell_key,
    top_profiles_key,
)
from core.forms import SmtpTestForm
from core.mixins import SuperuserRequiredMixin
from core.notifications.email import send_email
from jobs.models import Job
from profiles.consts import Status
from profiles.models import Preference, Profile

logger = logging.getLogger(__name__)


class AdminLoginView(LoginView):
    template_name = "registration/login.html"
    success_url = "/dashboard/"


def _build_shell_context():
    today = timezone.localdate()
    now = timezone.now()
    month_start = today.replace(day=1)
    seven_days_out = now + timedelta(days=7)

    profile_stats = Profile.objects.aggregate(
        profile_count=Count("id"),
        profiles_today=Count("id", filter=Q(created_on__date=today)),
        linkedin_gate_failed=Count(
            "id",
            filter=Q(linkedin_quality_ok=False) & ~Q(linkedin_raw=""),
        ),
    )
    job_stats = Job.objects.aggregate(
        job_count=Count("id"),
        jobs_today=Count("id", filter=Q(created_on__date=today)),
    )
    assessment_stats = Assessment.objects.aggregate(
        assessment_count=Count("id"),
        assessments_today=Count("id", filter=Q(created_on__date=today)),
        bucket_low=Count("id", filter=Q(score__lte=25)),
        bucket_mid_low=Count("id", filter=Q(score__gt=25, score__lte=50)),
        bucket_mid_high=Count("id", filter=Q(score__gt=50, score__lte=75)),
        bucket_high=Count("id", filter=Q(score__gt=75)),
        highly_suitable_count=Count("id", filter=Q(score__gte=80)),
        highly_suitable_today=Count(
            "id", filter=Q(score__gte=80, created_on__date=today)
        ),
    )

    sub_stats = Subscription.objects.aggregate(
        pending_payments=Count("id", filter=Q(status=SubscriptionStatus.PENDING)),
        expiring_soon=Count(
            "id",
            filter=Q(
                status=SubscriptionStatus.ACTIVE,
                expires_at__lte=seven_days_out,
                expires_at__gt=now,
            ),
        ),
        active_subs=Count(
            "id",
            filter=Q(status=SubscriptionStatus.ACTIVE, expires_at__gt=now),
        ),
        mrr=Sum(
            "amount_paid",
            filter=Q(status=SubscriptionStatus.ACTIVE, expires_at__gt=now),
        ),
        paid_this_month=Sum(
            "amount_paid",
            filter=Q(
                started_at__date__gte=month_start,
                status__in=SUB_PAID_STATUSES,
            ),
        ),
    )

    pref_pipeline_rows = Preference.objects.values("status").annotate(c=Count("id"))
    preference_pipeline = {row["status"]: row["c"] for row in pref_pipeline_rows}
    waiting_admin = preference_pipeline.get(Status.WAITING_ADMIN, 0)
    waiting_payment = preference_pipeline.get(Status.WAITING_PAYMENT, 0)
    running_prefs = preference_pipeline.get(Status.RUNNING, 0)
    expired_prefs = preference_pipeline.get(Status.EXPIRED, 0)

    latest_subs = list(
        Subscription.objects.select_related("profile", "plan").order_by("-created_on")[
            :5
        ]
    )

    return {
        **profile_stats,
        **job_stats,
        **assessment_stats,
        "waiting_admin": waiting_admin,
        "waiting_payment_count": waiting_payment,
        "running_prefs": running_prefs,
        "expired_prefs": expired_prefs,
        "pref_pipeline_total": (
            waiting_admin + waiting_payment + running_prefs + expired_prefs
        ),
        "pending_payments": sub_stats["pending_payments"] or 0,
        "expiring_soon": sub_stats["expiring_soon"] or 0,
        "active_subs": sub_stats["active_subs"] or 0,
        "mrr": sub_stats["mrr"] or 0,
        "paid_this_month": sub_stats["paid_this_month"] or 0,
        "latest_subs": latest_subs,
    }


def _build_charts_payload():
    today = timezone.localdate()
    thirty_days_ago = today - timedelta(days=29)
    date_range = [thirty_days_ago + timedelta(days=i) for i in range(30)]

    assess_rows = (
        Assessment.objects.filter(created_on__date__range=[thirty_days_ago, today])
        .annotate(date=TruncDate("created_on"))
        .values("date")
        .annotate(count=Count("id"))
    )
    assess_counts = {row["date"]: row["count"] for row in assess_rows}

    sub_rows = (
        Subscription.objects.filter(
            started_at__date__range=[thirty_days_ago, today],
            status__in=SUB_PAID_STATUSES,
        )
        .annotate(date=TruncDate("started_at"))
        .values("date")
        .annotate(count=Count("id"))
    )
    sub_counts = {row["date"]: row["count"] for row in sub_rows}

    return {
        "date_labels": [d.strftime("%Y-%m-%d") for d in date_range],
        "daily_assessments": [assess_counts.get(d, 0) for d in date_range],
        "daily_subs": [sub_counts.get(d, 0) for d in date_range],
    }


def _build_top_profiles():
    today = timezone.localdate()
    thirty_days_ago = today - timedelta(days=29)

    profile_rows = (
        Assessment.objects.filter(created_on__date__gte=thirty_days_ago)
        .values("preference__profile_id")
        .annotate(assessment_count=Count("id"), best_score=Max("score"))
        .order_by("-best_score", "-assessment_count")[:10]
    )
    rows = list(profile_rows)
    profile_ids = [r["preference__profile_id"] for r in rows]
    profiles_by_id = {p.id: p for p in Profile.objects.filter(id__in=profile_ids)}

    top_profiles = []
    for row in rows:
        profile = profiles_by_id.get(row["preference__profile_id"])
        if profile is None:
            continue
        profile.assessment_count = row["assessment_count"]
        profile.best_score = row["best_score"]
        top_profiles.append(profile)
    return top_profiles


class DashboardView(SuperuserRequiredMixin, View):
    def get(self, request):
        key = shell_key()
        context = cache.get(key)
        if context is None:
            context = _build_shell_context()
            cache.set(key, context, SHELL_TTL)
        context = {**context, "now": timezone.now()}
        return render(request, "dashboard.html", context)


class DashboardChartsFragmentView(SuperuserRequiredMixin, View):
    def get(self, request):
        key = charts_key()
        payload = cache.get(key)
        if payload is None:
            payload = _build_charts_payload()
            cache.set(key, payload, CHARTS_TTL)
        return JsonResponse(payload)


class DashboardTopProfilesFragmentView(SuperuserRequiredMixin, View):
    def get(self, request):
        key = top_profiles_key()
        top_profiles = cache.get(key)
        if top_profiles is None:
            top_profiles = _build_top_profiles()
            cache.set(key, top_profiles, TOP_PROFILES_TTL)
        return render(
            request,
            "_partials/dashboard_top_profiles.html",
            {"top_profiles": top_profiles},
        )


class DashboardRecentAssessmentsFragmentView(SuperuserRequiredMixin, View):
    def get(self, request):
        recent_qs = Assessment.objects.select_related(
            "job", "preference__profile"
        ).order_by("-created_on")
        paginator = Paginator(recent_qs, 10)
        recent_assessments = paginator.get_page(request.GET.get("page", 1))
        return render(
            request,
            "_partials/dashboard_recent_assessments.html",
            {"recent_assessments": recent_assessments},
        )


class SmtpTestView(SuperuserRequiredMixin, View):
    template_name = "settings/smtp_test.html"

    def _context(self, form):
        return {
            "form": form,
            "config": {
                "host": settings.EMAIL_HOST or "(unset)",
                "port": settings.EMAIL_PORT,
                "user": settings.EMAIL_HOST_USER or "(unset)",
                "use_ssl": settings.EMAIL_USE_SSL,
                "use_tls": settings.EMAIL_USE_TLS,
                "from": settings.DEFAULT_FROM_EMAIL,
                "configured": bool(
                    settings.EMAIL_HOST
                    and settings.EMAIL_HOST_USER
                    and settings.EMAIL_HOST_PASSWORD
                ),
            },
        }

    def get(self, request):
        return render(request, self.template_name, self._context(SmtpTestForm()))

    def post(self, request):
        form = SmtpTestForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, self._context(form))

        to = form.cleaned_data["to"]
        try:
            sent = send_email(
                subject=form.cleaned_data["subject"],
                to=[to],
                body=form.cleaned_data["body"],
            )
        except (smtplib.SMTPException, OSError) as exc:
            logger.exception("smtp test failed")
            messages.error(request, f"Send failed: {exc.__class__.__name__}: {exc}")
            return render(request, self.template_name, self._context(form))

        if sent:
            messages.success(request, f"Sent test email to {to}.")
        else:
            messages.warning(request, "send() returned 0 — check SMTP env vars.")
        return redirect("smtp_test")
