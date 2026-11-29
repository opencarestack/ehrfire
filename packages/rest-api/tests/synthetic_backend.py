"""Test-only permit backend. Never shipped in a wheel or selected by app settings."""

from datetime import timedelta

from ehrfire_core.authorization import AuthorizationDecision, AuthorizationRequest, QueryConstraint


class SyntheticBackend:
    def evaluate(self, request: AuthorizationRequest) -> AuthorizationDecision:
        return AuthorizationDecision(
            request=request,
            permit=True,
            constraint=QueryConstraint(request.tenant_id, request.resource_type),
            policy_version="synthetic-test/1",
            authority_revision="test-1",
            expires_at=request.evaluated_at + timedelta(seconds=30),
        )

    def is_current(self, decision: AuthorizationDecision) -> bool:
        return True


class CrashingBackend(SyntheticBackend):
    def evaluate(self, request):
        raise RuntimeError("sensitive diagnostic must not escape")


class InvalidBackend:
    pass
