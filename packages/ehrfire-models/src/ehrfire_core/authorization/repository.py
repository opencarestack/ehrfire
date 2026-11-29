"""The only application entry to clinical storage. In-process code is trusted.

Package CI prohibits consumers from importing storage internals. This is not a
sandbox for hostile plugins or a substitute for database privileges (M04/M07).
"""

from __future__ import annotations

from django.db import transaction

from .contracts import Action, AuthorizationRequest
from .enforcement import AccessDenied, evaluate, validate_request
from .scope import PolicyScope, active_scope


def protected(action: Action):
    def decorate(operation):
        def enforced(*args, authorization: AuthorizationRequest | None = None, **kwargs):
            if args or type(authorization) is not AuthorizationRequest:
                raise AccessDenied()
            request = authorization
            try:
                validate_request(request)
            except Exception:
                raise AccessDenied() from None
            tenant = kwargs.get("tenant")
            logical_id = kwargs.get("logical_id")
            if action == Action.CREATE:
                logical_id = kwargs.get("payload", {}).get("id")
            if (
                tenant is None
                or request.tenant_id != tenant.pk
                or request.action != action
                or request.resource_type != kwargs.get("resource_type")
                or request.logical_id != logical_id
                or request.version != (kwargs.get("version") if action == Action.VREAD else None)
            ):
                raise AccessDenied()
            # Enforce membership/action ceiling even for non-HTTP callers and permissive plugins.
            from ehrfire_core.tenancy.models import Tenant, TenantMembership

            with transaction.atomic():
                active_tenant = (
                    Tenant.objects.select_for_update().filter(pk=tenant.pk, is_active=True).first()
                )
                if active_tenant is None:
                    raise AccessDenied()
                members = TenantMembership.objects.select_for_update().filter(
                    tenant=active_tenant,
                    is_active=True,
                    user__is_active=True,
                    user_id=request.principal.subject,
                )
                if action in {Action.CREATE, Action.UPDATE, Action.DELETE}:
                    members = members.filter(role__in=["clinician", "nurse", "administrator"])
                memberships = list(members.select_related("user"))
                if not memberships:
                    raise AccessDenied()
                actor = kwargs.get("actor")
                if actor is not None and str(actor.pk) != request.principal.subject:
                    raise AccessDenied()
                backend, decision = evaluate(request)
                if action in {Action.CREATE, Action.UPDATE, Action.DELETE}:
                    kwargs["actor"] = memberships[0].user
                    kwargs["request_id"] = request.correlation_id
                if action == Action.SEARCH:
                    kwargs["_constraint"] = decision.constraint
                scope = PolicyScope(backend, decision)
                token = active_scope.set(scope)
                try:
                    result = operation(**kwargs)
                    from ehrfire_core.fhir_store.integrity import verify_version

                    versions = (
                        result
                        if isinstance(result, list)
                        else [
                            getattr(result, "version", result)
                            if action == Action.CREATE
                            else result
                        ]
                    )
                    for accepted in versions:
                        verify_version(accepted)
                    if action in {Action.READ, Action.VREAD, Action.HISTORY, Action.SEARCH}:
                        from ehrfire_core.fhir_store.services import record_audit_event

                        version = result
                        if action == Action.SEARCH:
                            version = None
                        elif action == Action.HISTORY:
                            version = result[0] if result else None
                        record_audit_event(
                            tenant=active_tenant,
                            action=action.value,
                            resource_type=request.resource_type,
                            version=version,
                            actor=memberships[0].user,
                            request_id=request.correlation_id,
                        )
                    # No lazy querysets may escape a policy scope.
                    # The kernel returns materialized rows.
                    scope.check()
                    from ehrfire_core.transactions import enlist

                    enlist(scope)
                    return result
                finally:
                    active_scope.reset(token)

        enforced.__name__ = operation.__name__
        enforced.__doc__ = operation.__doc__
        return enforced

    return decorate
