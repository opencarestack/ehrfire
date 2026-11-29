import { describe, expect, it } from "vitest";

import { capabilityState, configuredBrandName } from "./App";

describe("capabilityState", () => {
  it("reports only the exact active R5 foundation as ready", () => {
    expect(capabilityState(undefined, false)).toBe("Checking");
    expect(capabilityState(undefined, true)).toBe("Unavailable");
    expect(
      capabilityState(
        { resourceType: "CapabilityStatement", fhirVersion: "5.0.0", status: "active" },
        false,
      ),
    ).toBe("R5 capability detected");
    expect(
      capabilityState(
        { resourceType: "CapabilityStatement", fhirVersion: "4.0.1", status: "active" },
        false,
      ),
    ).toBe("Unsupported configuration");
  });
});

describe("configuredBrandName", () => {
  it("uses EHRFire as the default engine brand", () => {
    expect(configuredBrandName(undefined)).toBe("EHRFire");
    expect(configuredBrandName("   ")).toBe("EHRFire");
  });

  it("accepts an operator-selected visible product name", () => {
    expect(configuredBrandName("  Synthetic Clinic Record  ")).toBe("Synthetic Clinic Record");
  });
});
