import assert from "node:assert/strict";
import { test } from "node:test";
import { createEhrfireClient, readResource, searchResources } from "../src/index.ts";

const tenant = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa";
await test("browser search uses body, same origin, CSRF and no cache", async () => {
  const original = globalThis.fetch;
  try {
    globalThis.fetch = async (url, init) => {
      assert.equal(url, "/fhir/R5/Patient/_search");
      assert.equal(init.method, "POST");
      assert.equal(init.credentials, "include");
      assert.equal(init.redirect, "error");
      assert.equal(init.cache, "no-store");
      assert.equal(init.headers["X-CSRFToken"], "synthetic-csrf");
      assert.ok(init.body.includes("SYNTHETIC"));
      return new Response(JSON.stringify({ resourceType: "Bundle", type: "searchset" }), {
        headers: { "Content-Type": "application/fhir+json" },
      });
    };
    await searchResources(tenant, "Patient", { name: "SYNTHETIC" }, "synthetic-csrf");
    await assert.rejects(searchResources(tenant, "Patient", {}, ""), /CSRF/);
    await assert.rejects(readResource(tenant, "Patient", "../../internal"), /identity/);
    await assert.rejects(readResource(tenant, "Patient", ".."), /identity/);
    await assert.rejects(readResource("-".repeat(36), "Patient", "patient"), /tenant/);
    await assert.rejects(readResource(tenant, "Organization", "synthetic"), /identity/);
  } finally {
    globalThis.fetch = original;
  }
});

await test("errors cannot echo upstream payloads or silently accept a different identity", async () => {
  const original = globalThis.fetch;
  try {
    globalThis.fetch = async () => new Response("SYNTHETIC sensitive", { status: 403 });
    await assert.rejects(readResource(tenant, "Patient", "patient"), {
      message: "EHRFire request failed (403)",
    });
    globalThis.fetch = async () =>
      new Response("SYNTHETIC sensitive", { headers: { "Content-Type": "application/fhir+json" } });
    await assert.rejects(readResource(tenant, "Patient", "patient"), {
      message: "Invalid EHRFire JSON response",
    });
    globalThis.fetch = async () =>
      new Response(JSON.stringify({ resourceType: "Patient", id: "other" }), {
        headers: { "Content-Type": "application/fhir+json" },
      });
    await assert.rejects(readResource(tenant, "Patient", "patient"), /identity mismatch/);
    globalThis.fetch = async () =>
      new Response("{}", { headers: { "Content-Type": "application/fhir+json-invalid" } });
    await assert.rejects(readResource(tenant, "Patient", "patient"), /media type/);
  } finally {
    globalThis.fetch = original;
  }
});

await test("embedded clients use the configured same-origin mount", async (context) => {
  const fetch = context.mock.method(globalThis, "fetch", async (url) => {
    assert.equal(url, "/tools/records/fhir/R5/Patient/example");
    return new Response(JSON.stringify({ resourceType: "Patient", id: "example" }), {
      headers: { "Content-Type": "application/fhir+json" },
    });
  });

  const client = createEhrfireClient({ basePath: "/tools/records/" });
  assert.equal((await client.readResource(tenant, "Patient", "example")).id, "example");

  for (const basePath of [
    "https://external.invalid",
    "//external.invalid",
    "records",
    "/records/../internal",
    "/records/%2f",
    "/records?target=x",
  ]) {
    assert.throws(() => createEhrfireClient({ basePath }), /same-origin/);
  }
  assert.equal(fetch.mock.callCount(), 1);
});
