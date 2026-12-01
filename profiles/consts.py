from datetime import timedelta

from django.db import models

# A CV user may change their CV text once per this window (each change = 1 LLM call).
CV_EDIT_COOLDOWN = timedelta(days=1)


class Status(models.TextChoices):
    WAITING_PAYMENT = "waiting_payment", "Waiting Payment"
    WAITING_ADMIN = "waiting_admin", "Waiting Admin"
    RUNNING = "running", "Running"
    EXPIRED = "expired", "Expired"
