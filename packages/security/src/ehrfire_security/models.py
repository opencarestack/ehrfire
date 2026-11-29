from django.conf import settings
from django.db import models


class SessionFence(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, primary_key=True
    )
    generation = models.UUIDField()

    def __str__(self):
        return "Service session fence"


class ImmutableQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise TypeError("Session termination evidence is append-only")

    def delete(self):
        raise TypeError("Session termination evidence is append-only")

    def bulk_create(self, *args, **kwargs):
        raise TypeError("Session termination evidence requires individual writes")

    def bulk_update(self, *args, **kwargs):
        raise TypeError("Session termination evidence is append-only")


class SessionTermination(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    generation_hash = models.CharField(max_length=64)
    reason = models.CharField(
        max_length=24, choices=[("manual", "Manual"), ("incident", "Incident")]
    )
    occurred_at = models.DateTimeField(auto_now_add=True)
    objects = models.Manager.from_queryset(ImmutableQuerySet)()

    def __str__(self):
        return "Service session termination"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise TypeError("Session termination evidence is append-only")
        self.full_clean()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Session termination evidence is append-only")
