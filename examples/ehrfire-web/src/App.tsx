import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";

interface CapabilityStatement {
  resourceType: "CapabilityStatement";
  fhirVersion: string;
  status: string;
}

export function capabilityState(
  capability: CapabilityStatement | undefined,
  failed: boolean,
): string {
  if (failed) return "Unavailable";
  if (!capability) return "Checking";
  return capability.fhirVersion === "5.0.0" && capability.status === "active"
    ? "R5 capability detected"
    : "Unsupported configuration";
}

export function configuredBrandName(value: string | undefined): string {
  return value?.trim() || "EHRFire";
}

async function getCapabilityStatement(): Promise<CapabilityStatement> {
  const response = await fetch("/fhir/R5/metadata", {
    credentials: "same-origin",
    headers: { Accept: "application/fhir+json" },
  });
  if (!response.ok) throw new Error("Capability statement unavailable");
  return (await response.json()) as CapabilityStatement;
}

export function App() {
  const productName = configuredBrandName(import.meta.env.VITE_EHRFIRE_BRAND_NAME);
  useEffect(() => {
    document.title = productName;
  }, [productName]);
  const capability = useQuery({
    queryKey: ["fhir-r5-capability"],
    queryFn: getCapabilityStatement,
  });
  const state = capabilityState(capability.data, capability.isError);

  return (
    <main>
      <header>
        <strong>{productName}</strong>
        <span>Engineering foundation</span>
      </header>
      <section aria-labelledby="foundation-title">
        <p className="eyebrow">FHIR R5 · Django · React</p>
        <h1 id="foundation-title">A safe, interoperable clinical-record foundation.</h1>
        <p>
          Clinical workflows and production health data remain disabled. This client currently
          verifies only the public capability statement.
        </p>
      </section>
      <section className="status-card" aria-labelledby="status-title">
        <h2 id="status-title">Repository status</h2>
        <output aria-live="polite">{state}</output>
      </section>
    </main>
  );
}
