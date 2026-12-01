from django.db import models

OPEN_TO_WORK_DISCOUNT = 15000


class SubscriptionStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    ACTIVE = "ACTIVE", "Active"
    EXPIRED = "EXPIRED", "Expired"
    CANCELLED = "CANCELLED", "Cancelled"
    REPLACED = "REPLACED", "Replaced"


# Statuses of subscriptions that were actually paid (revenue counting).
SUB_PAID_STATUSES = [
    SubscriptionStatus.ACTIVE,
    SubscriptionStatus.EXPIRED,
    SubscriptionStatus.REPLACED,
]
