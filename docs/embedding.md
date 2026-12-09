# Embed EHRFire in a Django project

Install `ehrfire-models` for the Django apps and policy-enforcing repository.
Add both record store apps to the host's `INSTALLED_APPS`.

```python
INSTALLED_APPS += ["ehrfire_core.tenancy", "ehrfire_core.fhir_store"]
```

Run the host's `python manage.py migrate`. The EHRFire migrations use the host's
`AUTH_USER_MODEL` and keep the `emrfire_tenancy` and `emrfire_fhir_store` app labels.
For projects that also need schema-derived R5 tables, see the
[models package guide](../packages/ehrfire-models/README.md#install-schema-derived-django-models).
Configure the [R5 model selection](../packages/ehrfire-models/README.md#select-r5-models)
in the host's `settings.py` to choose the generated models and narrow its FHIR REST resources.

Install `ehrfire-api` for HTTP access and add `rest_framework` to the host's
`INSTALLED_APPS`. Mount the FHIR routes at a prefix of your choice:

```python
from django.urls import include, path

urlpatterns = [
    path("records/", include("ehrfire_api.fhir_urls")),
]
```

This exposes metadata at `/records/fhir/R5/metadata` and OpenAPI at
`/records/fhir/R5/openapi.json`. Resource links and the OpenAPI server URL
follow the mount. For multiple mounts, give each `include` a unique Django
namespace.

The REST layer uses the host's DRF authentication. For browser sessions,
configure DRF's `SessionAuthentication` and the host's session and CSRF
middleware. Requests select a tenant via `X-EHRFIRE-Tenant-ID`. EHRFire checks
active membership and applies `EHRFIRE_AUTHORIZATION_BACKEND` in the core
repository. A host with no configured backend denies resource access by
default. The FHIR URL configuration contains only FHIR routes.

The JS package is built and packed from the same workspace. Set the prefix
when embedding it in a same-origin browser app:

```ts
import { createEhrfireClient } from "ehrfirejs";

const client = createEhrfireClient({ basePath: "/records" });
const patient = await client.readResource(tenantId, "Patient", patientId);
```

Run `pnpm --filter ehrfirejs pack` to create the installable tarball.
The standard top-level client functions use the standalone application's
root URL. See the [standalone guide](standalone.md) for the reference server
and Compose stack.
