---
name: implement-feature
description: Plan and implement a focused EHRFire feature or bug fix across the Django packages, clients, or standalone example.
---

# Implement a feature

Start with an observable result. For a bug, reproduce it with a synthetic input through the same entry point the caller used. For a multi-step feature, give each step a runnable acceptance case.

| If the change affects                                      | Start in                                  |
| ---------------------------------------------------------- | ----------------------------------------- |
| FHIR schema selection, validation, tenancy or persistence  | `packages/ehrfire-models`                 |
| HTTP routes, Bundle handling or standalone Django settings | `packages/ehrfire-api`                    |
| HTTP safety middleware or service sessions                 | `packages/security`                       |
| Python client or TypeScript client                         | `packages/client` or `packages/ehrfirejs` |
| Browser demo                                               | `examples/ehrfire-web`                    |

Trace one caller through the owning package and check the existing test that exercises it. For example, for a new resource setting, follow it from the host’s Django settings to discovery, generated models and public metadata. Verify standalone environment and Compose wiring when the setting is exposed there.

Implement the smallest complete change in the owner. Update affected callers, generated outputs and user instructions together. Check the host integration when a change depends on app labels, URL prefixes, session settings or migrations. See the [embedding guide](../../../docs/embedding.md).
