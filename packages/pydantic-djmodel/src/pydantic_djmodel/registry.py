"""Discover trusted Pydantic schemas and register their Django models on import."""

from __future__ import annotations

from collections.abc import Iterable
from importlib import import_module
from inspect import isabstract
from pkgutil import iter_modules
from types import ModuleType

from pydantic import BaseModel

from .generator import GenerationConfig, generate_django_module
from .ir import ModelResolver


def register_models(
    namespace: dict,
    source: str | ModuleType,
    *,
    app_label: str,
    base: type[BaseModel] = BaseModel,
    exclude: Iterable[str] = (),
    mapping_profile: str = "default",
    resolve_model: ModelResolver | None = None,
    reserved_field_prefix: str = "source",
) -> None:
    """Call from an installed Django app's models module with ``globals()``.

    Inspect the source module and its immediate modules, skipping subpackages.
    Exclude simple or fully qualified class names. A profile can preserve fields
    that refer to excluded or otherwise opaque types as JSON.
    """
    if isinstance(exclude, str):
        raise TypeError("exclude must be a collection of model names")
    exclusions = frozenset(exclude)

    def excluded(model: type[BaseModel]) -> bool:
        return (
            model.__name__ in exclusions or f"{model.__module__}.{model.__qualname__}" in exclusions
        )

    package = import_module(source) if isinstance(source, str) else source
    modules = [package]
    modules.extend(
        import_module(entry.name)
        for entry in iter_modules(getattr(package, "__path__", ()), f"{package.__name__}.")
        if not entry.ispkg
    )
    discovered = {
        model
        for module in modules
        for model in vars(module).values()
        if isinstance(model, type)
        and issubclass(model, base)
        and model is not base
        and model.__module__ == module.__name__
        and not isabstract(model)
        and not excluded(model)
    }

    def resolve(annotation: type) -> type[BaseModel] | None:
        model = annotation if issubclass(annotation, BaseModel) else None
        if model is None and resolve_model is not None:
            model = resolve_model(annotation)
        return model if model is not None and not excluded(model) else None

    generated = generate_django_module(
        sorted(discovered, key=lambda model: (model.__module__, model.__qualname__)),
        GenerationConfig(
            namespace["__name__"], app_label=app_label, mapping_profile=mapping_profile
        ),
        resolve_model=resolve,
        reserved_field_prefix=reserved_field_prefix,
        child_model_prefix="Djmodel",
    )
    # Compile only source emitted by our generator for local, trusted schema modules.
    exec(compile(generated.source, f"<{namespace['__name__']}>", "exec"), namespace)  # noqa: S102
