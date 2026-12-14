type Dimension = {
  id: string;
  title: string;
  scope_kind: string;
  state: string;
  limit: string;
  evidence_refs: string[];
};

type ScopeInventory = {
  contract_version: "1";
  catalog_version: "1";
  scope: "preparation_scope_dimensions";
  catalog_sha256: string;
  inventory_exhaustive: false;
  case_applicability_assessed: false;
  dimensions: Dimension[];
};

const stateLabels: Record<string, string> = {
  implementation_present: "Yra vietinis funkcionalumas",
  external_evidence_needed: "Reikia išorinio patvirtinimo",
  business_decision_needed: "Reikia verslo sprendimo",
  source_examples_needed: "Reikia dokumentų pavyzdžių",
  excluded: "Už šio etapo ribų",
};

const allowedPairs: Record<string, string> = {
  local_implementation: "implementation_present",
  authoritative_external_fact: "external_evidence_needed",
  human_policy: "business_decision_needed",
  source_quality: "source_examples_needed",
  excluded: "excluded",
};

function text(value: unknown, max: number): value is string {
  return typeof value === "string" && value.trim().length > 0 && value.length <= max &&
    !/[\u0000-\u001f\u007f]/.test(value);
}

export function validScopeInventory(value: any): value is ScopeInventory {
  if (!value || value.contract_version !== "1" || value.catalog_version !== "1" ||
      value.scope !== "preparation_scope_dimensions" || value.inventory_exhaustive !== false ||
      value.case_applicability_assessed !== false ||
      typeof value.catalog_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(value.catalog_sha256) ||
      !Array.isArray(value.dimensions) || value.dimensions.length !== 8) return false;
  const ids = new Set<string>();
  return value.dimensions.every((item: any) => {
    if (!item || !text(item.id, 80) || !/^[a-z][a-z0-9_]*$/.test(item.id) || ids.has(item.id) ||
        !text(item.title, 300) || !text(item.limit, 2000) ||
        typeof item.scope_kind !== "string" || typeof item.state !== "string" ||
        !Object.hasOwn(allowedPairs, item.scope_kind) || allowedPairs[item.scope_kind] !== item.state ||
        !Array.isArray(item.evidence_refs) || item.evidence_refs.length < 1 || item.evidence_refs.length > 8 ||
        !item.evidence_refs.every((ref: unknown) => text(ref, 300) &&
          !ref.includes("..") && /^[A-Za-z0-9_./-]+$/.test(ref) && !ref.startsWith("/"))) return false;
    ids.add(item.id);
    return true;
  });
}

export default function PreparationScopeInventory({ value }: { value: unknown }) {
  if (value === undefined) return null;
  if (!validScopeInventory(value)) return <p>Modulio ribų sąrašo parodyti nepavyko. Atnaujinkite peržiūrą.</p>;
  return <details>
    <summary>Modulio ribos ir likusios priklausomybės</summary>
    <p>Čia aprašytas bendras parengimo modulis. Tai nėra šios deklaracijos patikrų rezultatas ar leidimas ją pateikti.</p>
    <ul>{value.dimensions.map(item => <li key={item.id}>
      <strong>{item.title}</strong> · {stateLabels[item.state]}
      <p>{item.limit}</p>
    </li>)}</ul>
  </details>;
}
