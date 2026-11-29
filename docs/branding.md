# EHRFire identity and white-labeling

EHRFire is the project, package, release, and administrative engine identity.
A deployment's visible product identity is configuration, not a fork or a
package rename.

## Implemented name configuration

| Surface                                | Configuration             | Default   |
| -------------------------------------- | ------------------------- | --------- |
| Django FHIR capability metadata        | `EHRFIRE_BRAND_NAME`      | `EHRFire` |
| Separate `examples/ehrfire-web` client | `VITE_EHRFIRE_BRAND_NAME` | `EHRFire` |

The React value is build-time Vite configuration. The Django value is runtime
deployment configuration. A release pipeline should set both from the same
approved operator brand.

Logo, theme, domain, locale, and tenant-specific brand configuration are
planned extension points, not implemented capabilities. They must remain
presentation concerns and must not change the `ehrfire_*` Python packages or preserved legacy
Django app labels, migrations, database constraints, API semantics, or release
identifiers.

## Attribution and interoperability marks

White-label distributions must retain the applicable `LICENSE`, `NOTICE`,
third-party attribution, and administrative security/version provenance. The
visible clinician UI does not have to use the EHRFire name.

EHRFire implements the HL7 FHIR standard but is not an HL7 product. Do not
style the project name as though it contains `FHIR`, copy or approximate the
HL7 FHIR flame, or imply HL7 approval or endorsement. Complete qualified
trademark and distribution review before a public release. Follow the
[HL7 trademark guidelines](https://info.hl7.org/hl7-trademark-guidelines) when
referring to the standard or using any HL7 marks.
