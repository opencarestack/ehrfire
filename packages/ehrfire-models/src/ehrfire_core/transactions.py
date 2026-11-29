"""Atomic groups of repository calls, with every policy rechecked before commit.

No permission is granted by entering this context. Call only the ordinary public
repository operations inside it; no caller may import chart ORM to bypass them.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from django.db import transaction

from .authorization.enforcement import AccessDenied

_group = ContextVar("ehrfire_repository_group", default=None)


@dataclass
class RepositoryGroup:
    _scopes: list = field(default_factory=list)
    _checks: list = field(default_factory=list)

    def require_current(self, check):
        self._checks.append(check)

    def decision_evidence(self):
        return [
            {
                "decision_id": str(scope.decision.decision_id),
                "policy_version": scope.decision.policy_version,
                "authority_revision": scope.decision.authority_revision,
            }
            for scope in self._scopes
        ]

    def check(self):
        if not self._scopes:
            raise AccessDenied()
        for scope in self._scopes:
            scope.check()
        for check in self._checks:
            if check() is not True:
                raise AccessDenied()


def enlist(scope):
    group = _group.get()
    if group is not None:
        group._scopes.append(scope)


@contextmanager
def atomic_repository():
    if _group.get() is not None:
        raise AccessDenied()  # No independent/nested commit boundary.
    group = RepositoryGroup()
    token = _group.set(group)
    try:
        with transaction.atomic():
            yield group
            group.check()
    finally:
        _group.reset(token)
