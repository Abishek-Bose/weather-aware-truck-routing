import uuid

from django.db import models


class PlanSnapshot(models.Model):
    """One computed plan, kept so a result can be looked at again."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request = models.JSONField()
    response = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
