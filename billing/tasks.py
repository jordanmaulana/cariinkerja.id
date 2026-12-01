from __future__ import annotations

import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from billing.consts import SubscriptionStatus
from billing.models import Subscription
from billing.services import activate_subscription, cancel_pending_subscription
from core.payments.mayar import (
    FAILED_STATUSES,
    PAID_STATUSES,
    MayarError,
    get_payment_status,
)

logger = logging.getLogger(__name__)

POLL_WINDOW_HOURS = 48
CHECKOUT_POLL_WINDOW_MINUTES = 10
CHECKOUT_POLL_INTERVAL_SECONDS = 30

# ponytail: task names pinned to their old module path. Prod beat rows
# (PeriodicTask.task, edited in admin, no migration) and countdown messages
# already in Redis use "core.tasks.*"; renaming orphans them silently. Drop the
# pin only together with a data migration rewriting PeriodicTask.task.


@shared_task(name="core.tasks.poll_pending_subscriptions")
def poll_pending_subscriptions():
    cutoff = timezone.now() - timedelta(hours=POLL_WINDOW_HOURS)
    qs = Subscription.objects.filter(
        status=SubscriptionStatus.PENDING,
        created_on__gte=cutoff,
    ).exclude(payment_ref="")
    activated = 0
    cancelled = 0
    errors = 0
    for sub in qs:
        try:
            result = get_payment_status(sub.payment_ref)
        except MayarError as exc:
            errors += 1
            logger.warning("Mayar status check failed for %s: %s", sub.id, exc)
            continue
        status_str = result["status"]
        if status_str in PAID_STATUSES:
            if activate_subscription(sub):
                activated += 1
        elif status_str in FAILED_STATUSES:
            if cancel_pending_subscription(sub):
                cancelled += 1
    logger.info(
        "poll_pending_subscriptions: activated=%d cancelled=%d errors=%d",
        activated,
        cancelled,
        errors,
    )
    return {"activated": activated, "cancelled": cancelled, "errors": errors}


@shared_task(name="core.tasks.expire_subscriptions")
def expire_subscriptions():
    """Flip ACTIVE subscriptions past their expires_at to EXPIRED.

    Cascades to preferences: a profile whose only-or-last live sub just
    expired has its RUNNING preferences flipped to EXPIRED too. Profiles
    still covered by another ACTIVE+unexpired sub are left untouched.
    Idempotent — safe to run on any interval via beat.
    """
    from profiles.consts import Status as PreferenceStatus
    from profiles.models import Preference

    now = timezone.now()
    expiring = Subscription.objects.filter(
        status=SubscriptionStatus.ACTIVE, expires_at__lte=now
    )
    profile_ids = list(expiring.values_list("profile_id", flat=True).distinct())
    expired = expiring.update(status=SubscriptionStatus.EXPIRED, updated_on=now)

    prefs_expired = 0
    if profile_ids:
        still_covered = set(
            Subscription.objects.filter(
                profile_id__in=profile_ids,
                status=SubscriptionStatus.ACTIVE,
                expires_at__gt=now,
            ).values_list("profile_id", flat=True)
        )
        uncovered = [pid for pid in profile_ids if pid not in still_covered]
        if uncovered:
            prefs_expired = Preference.objects.filter(
                profile_id__in=uncovered, status=PreferenceStatus.RUNNING
            ).update(status=PreferenceStatus.EXPIRED, updated_on=now)

    logger.info(
        "expire_subscriptions: expired=%d prefs_expired=%d", expired, prefs_expired
    )
    return {"expired": expired, "prefs_expired": prefs_expired}


@shared_task(bind=True, name="core.tasks.poll_subscription_after_checkout")
def poll_subscription_after_checkout(self, subscription_id: str):
    """Aggressively poll Mayar for a single subscription post-checkout.

    Self-reschedules every CHECKOUT_POLL_INTERVAL_SECONDS until the
    subscription leaves PENDING or CHECKOUT_POLL_WINDOW_MINUTES elapses
    since checkout. Webhook is the primary path; this is the fallback.
    """
    sub = Subscription.objects.filter(pk=subscription_id).first()
    if sub is None:
        logger.info("poll_after_checkout: sub=%s missing, drop", subscription_id)
        return
    if sub.status != SubscriptionStatus.PENDING:
        logger.info("poll_after_checkout: sub=%s status=%s, stop", sub.id, sub.status)
        return
    if not sub.payment_ref:
        logger.info("poll_after_checkout: sub=%s no payment_ref, drop", sub.id)
        return

    deadline = sub.created_on + timedelta(minutes=CHECKOUT_POLL_WINDOW_MINUTES)
    if timezone.now() >= deadline:
        logger.info("poll_after_checkout: sub=%s window elapsed, stop", sub.id)
        return

    try:
        result = get_payment_status(sub.payment_ref)
    except MayarError as exc:
        logger.warning("poll_after_checkout: sub=%s mayar error %s, retry", sub.id, exc)
        raise self.retry(countdown=CHECKOUT_POLL_INTERVAL_SECONDS, max_retries=None)

    status_str = result["status"]
    if status_str in PAID_STATUSES:
        activate_subscription(sub)
        return
    if status_str in FAILED_STATUSES:
        cancel_pending_subscription(sub)
        return

    self.apply_async(args=[subscription_id], countdown=CHECKOUT_POLL_INTERVAL_SECONDS)
