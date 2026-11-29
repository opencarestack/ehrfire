// Same-origin browser client. No workload/snapshot credential API is exposed here.
import type { FHIRBundle, FHIRResource } from "./schema";
export type * from "./schema";

const kinds = new Set(["Patient", "Encounter", "Observation"]);

function path(kind: string, id?: string): string {
  if (
    !kinds.has(kind) ||
    (id !== undefined && (!/^[A-Za-z0-9.-]{1,64}$/.test(id) || id === "." || id === ".."))
  ) {
    throw new Error("Invalid EHRFire resource identity");
  }
  return `/fhir/R5/${kind}${id === undefined ? "" : `/${id}`}`;
}

async function request(
  url: string,
  tenant: string,
  init: RequestInit = {},
): Promise<Record<string, unknown>> {
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(tenant))
    throw new Error("Invalid tenant identifier");
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      credentials: "include",
      cache: "no-store",
      redirect: "error",
      headers: { Accept: "application/fhir+json", "X-EHRFIRE-Tenant-ID": tenant, ...init.headers },
    });
  } catch {
    throw new Error("EHRFire transport failed");
  }
  if (!response.ok) throw new Error(`EHRFire request failed (${response.status})`);
  if (response.headers.get("Content-Type")?.split(";")[0]?.trim() !== "application/fhir+json") {
    throw new Error("Invalid EHRFire response media type");
  }
  let value: unknown;
  try {
    value = await response.json();
  } catch {
    throw new Error("Invalid EHRFire JSON response");
  }
  if (typeof value !== "object" || value === null || Array.isArray(value))
    throw new Error("Invalid EHRFire response");
  return value as Record<string, unknown>;
}

export async function readResource(
  tenant: string,
  kind: string,
  id: string,
): Promise<FHIRResource> {
  const value = await request(path(kind, id), tenant);
  if (value.resourceType !== kind || value.id !== id)
    throw new Error("EHRFire response identity mismatch");
  return value;
}

export async function searchResources(
  tenant: string,
  kind: string,
  parameters: Record<string, string>,
  csrfToken: string,
): Promise<FHIRBundle> {
  if (!csrfToken) throw new Error("CSRF token is required");
  const value = await request(`${path(kind)}/_search`, tenant, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded", "X-CSRFToken": csrfToken },
    body: new URLSearchParams(parameters).toString(),
  });
  if (value.resourceType !== "Bundle" || value.type !== "searchset")
    throw new Error("Invalid search response");
  return value;
}
