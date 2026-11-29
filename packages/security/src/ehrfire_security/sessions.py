"""Session fencing is local to one service database and never grants a role."""

import hashlib
import time
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in
from django.db import transaction
from django.dispatch import receiver

from .config import configuration
from .models import SessionFence, SessionTermination

SESSION_KEY = "service_security_v1"


@receiver(user_logged_in, dispatch_uid="ehrfire_security_session_v1")
def bind_session(sender, request, user, **kwargs):
    config = configuration()
    with transaction.atomic():
        # Lock the account first, including first-login/termination races.
        get_user_model().objects.select_for_update().get(pk=user.pk)
        fence, _ = SessionFence.objects.get_or_create(user=user, defaults={"generation": uuid4()})
        request.session[SESSION_KEY] = {
            "service_id": config.service_id,
            "generation": str(fence.generation),
            "issued_at": int(time.time()),
        }
        request.session.set_expiry(
            0 if settings.SESSION_EXPIRE_AT_BROWSER_CLOSE else config.session_max_age_seconds
        )


def session_is_current(request):
    config = configuration()
    binding = request.session.get(SESSION_KEY)
    if type(binding) is not dict or set(binding) != {"service_id", "generation", "issued_at"}:
        return False
    issued = binding["issued_at"]
    if (
        binding["service_id"] != config.service_id
        or type(issued) is not int
        or not 0 <= time.time() - issued < config.session_max_age_seconds
    ):
        return False
    # DB-backed fence, never a process-local permission cache.
    fence = SessionFence.objects.filter(user_id=request.user.pk, user__is_active=True).first()
    return fence is not None and str(fence.generation) == binding["generation"]


def terminate_sessions(*, user_id, reason):
    """Trusted operator/domain boundary; no unauthenticated/public termination API."""
    if reason not in {"manual", "incident"}:
        raise ValueError("Invalid termination reason")
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=user_id)
        generation = uuid4()
        SessionFence.objects.update_or_create(user=user, defaults={"generation": generation})
        return SessionTermination.objects.create(
            user=user,
            reason=reason,
            generation_hash=hashlib.sha256(str(generation).encode()).hexdigest(),
        )
