"""Property checks require the package's test dependency group; never silently replace it."""

import pytest

pytest.importorskip("hypothesis", reason="Install the package test group to run property checks")
from hypothesis import given
from hypothesis import strategies as st
from pydantic_djmodel.codec import decode, encode
from pydantic_djmodel.naming import camel_to_snake, stable_identifier

values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text() | st.binary(),
    lambda children: st.lists(children) | st.dictionaries(st.text(), children),
    max_leaves=20,
)


@given(values)
def test_nested_values_round_trip(value):
    assert encode(decode(encode(value), {})) == encode(value)


@given(
    st.text(
        alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_",
        min_size=1,
        max_size=300,
    ).filter(lambda v: v.strip("_"))
)
def test_identifiers_are_stable_bounded_and_idempotent(value):
    identifier = stable_identifier(value, limit=63)
    assert len(identifier) <= 63
    assert identifier.isidentifier()
    assert camel_to_snake(camel_to_snake(value)) == camel_to_snake(value)
    assert stable_identifier(value, limit=63) == identifier
