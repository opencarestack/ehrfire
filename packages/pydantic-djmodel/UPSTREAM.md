# Upstream provenance

This package was initialized on 4 September 2026 from the locally available
checkout of:

- Repository: <https://github.com/osl-incubator/pydantic-djmodel>
- Upstream branch: `main`
- Commit: `cec272907a07baf66d1341fa91fa9dd8acb9043a`
- Upstream release ancestor: `0.1.0` (`14a010e`)
- License: MIT, preserved in [`LICENSE`](LICENSE)

The initial `src/pydantic_djmodel` implementation, tests, authorship metadata,
and license were copied before adapting the package to the v2 build-time
generation architecture. The upstream implementation created Django model
classes dynamically at runtime. This workspace version instead emits
deterministic source and performs no `django.setup()` side effect on import.
