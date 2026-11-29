"""Migration-serializable scalar validators for checked-in generated fields."""

from __future__ import annotations

import re
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils.deconstruct import deconstructible

from .codec import decode


@deconstructible
class ScalarConstraints:
    def __init__(self, constraints):
        self.constraints = constraints

    def __call__(self, value):
        for name, bound in self.constraints.items():
            if isinstance(bound, dict) and name != "pattern":
                bound = decode(bound, {})
            if isinstance(value, Decimal) and name in {"gt", "ge", "lt", "le", "multiple_of"}:
                bound = Decimal(str(bound))
            valid = True
            if name == "gt":
                valid = value > bound
            elif name == "ge":
                valid = value >= bound
            elif name == "lt":
                valid = value < bound
            elif name == "le":
                valid = value <= bound
            elif name == "multiple_of":
                valid = Decimal(str(value)) % Decimal(str(bound)) == 0
            elif name == "min_length":
                valid = len(value) >= bound
            elif name == "max_length":
                valid = len(value) <= bound
            elif name == "pattern":
                if isinstance(bound, dict):
                    valid = re.search(bound["pattern"], value, bound["flags"]) is not None
                else:
                    valid = re.search(bound, value) is not None
            if not valid:
                raise ValidationError(
                    "Value violates generated scalar constraint.", code="generated_constraint"
                )

    def __eq__(self, other):
        return isinstance(other, ScalarConstraints) and self.constraints == other.constraints
