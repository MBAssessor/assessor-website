import React, { useEffect, useRef, useState } from "react";
import { preparationGet } from "../../api/orderDrafts";
import PreparationBusinessAssessment from "./PreparationBusinessAssessment";
import PreparationScopeInventory from "./PreparationScopeInventory";

const blockerMessages: Record<string, string> = {
  business_rule_coverage_incomplete: "Verslo taisyklių patikra dar neapima visų sąlygų.",
  conditional_rule_coverage_incomplete: "Sąlyginių taisyklių aprėptis nepilna.",
  conditional_rules_pending: "Kai kurios sąlyginės patikros dar neužbaigtos.",
  classifier_lists_unavailable: "Patikrai reikalingi žinynai neprieinami.",
  canonical_form_issues: "Deklaracijos formoje yra pastabų.",
  dataset_validation_failed: "Bendra deklaracijos duomenų patikra nepraeita.",
  full_declaration_review_required: "Reikalinga galutinė deklaracijos peržiūra.",
  attachment_package_approval_required: "Priedų paketas dar nepatvirtintas.",
  clarification_answer_source_stale: "Patikslinimo atsakymo šaltinis pasikeitė.",
  clarifications_require_review: "Yra nebaigtų patikslinimų.",
  declaration_profile_issues: "Deklaracijos formos patikroje yra pastabų.",
  declaration_classifiers_unavailable: "Deklaracijos žinynų patikra neprieinama.",
  declaration_conditions_pending: "Kai kurios deklaracijos sąlygos dar nepatikrintos.",
};

type Gap = {
  gap_id: string;
  kind: "pending_condition" | "classifier_unavailable";
  rules: string[];
  path: string | null;
  reason: string;
  label?: string;
  source_pages?: number[];
  classifier_list?: string;
};

type RuleInventory = {
  catalog_version: string;
  scope: string;
  profile_id: string;
  profile_sha256: string;
  inventory_sha256: string;
  inventory_exhaustive: false;
  official_source_provenance_verified: false;
  source: { source_url?: string; version?: string; volume?: string };
  rules: {
    rule_id: string; definition_text: string | null; definition_sha256: string | null;
    schema_links: { path: string; label: string; source_page: number | null }[];
    source_pages: number[]; schema_linked: boolean; validator_declared: boolean;
    emitted_condition_count: number; pending_condition_count: number;
    issue_occurrence_count: number; deferred_metadata: boolean;
  }[];
  summary: {
    definition_count: number; schema_link_occurrence_count: number; schema_linked_rule_count: number;
    validator_declared_rule_count: number; observed_condition_count: number;
    pending_condition_count: number; issue_occurrence_count: number; union_rule_count: number;
    unmatched: {
      definition_without_schema_links: string[]; schema_links_without_definition: string[];
      schema_links_without_validator_declaration: string[];
      validator_declarations_without_schema_links: string[];
      observed_without_validator_declaration: string[];
    };
  };
};

const unmatchedLabels: Record<keyof RuleInventory["summary"]["unmatched"], string> = {
  definition_without_schema_links: "Katalogo aprašai be schemos laukų ryšių",
  schema_links_without_definition: "Schemos ryšiai be katalogo aprašo",
  schema_links_without_validator_declaration: "Schemos ryšiai be validatoriaus deklaracijos",
  validator_declarations_without_schema_links: "Validatoriaus deklaracijos be schemos laukų ryšių",
  observed_without_validator_declaration: "Išvestos sąlygos be validatoriaus deklaracijos",
};

function validRuleInventory(value: any): value is RuleInventory {
  if (!value || typeof value !== "object" || !Array.isArray(value.rules) ||
      !value.summary || typeof value.summary !== "object" ||
      !value.summary.unmatched || typeof value.summary.unmatched !== "object" ||
      !value.source || typeof value.source !== "object" ||
      value.inventory_exhaustive !== false || value.official_source_provenance_verified !== false) return false;
  const countKeys = ["definition_count", "schema_link_occurrence_count", "schema_linked_rule_count",
    "validator_declared_rule_count", "observed_condition_count", "pending_condition_count",
    "issue_occurrence_count", "union_rule_count"];
  if (countKeys.some(key => !Number.isInteger(value.summary[key]) || value.summary[key] < 0)) return false;
  if (Object.keys(unmatchedLabels).some(key => !Array.isArray(value.summary.unmatched[key]) ||
      value.summary.unmatched[key].some((id: unknown) => typeof id !== "string"))) return false;
  return value.rules.every((rule: any) => rule && typeof rule.rule_id === "string" &&
    (rule.definition_text === null || typeof rule.definition_text === "string") &&
    (rule.definition_sha256 === null || typeof rule.definition_sha256 === "string") &&
    Array.isArray(rule.schema_links) && rule.schema_links.every((link: any) => link &&
      typeof link.path === "string" && typeof link.label === "string" &&
      (link.source_page === null || Number.isInteger(link.source_page))) &&
    Array.isArray(rule.source_pages) && rule.source_pages.every((page: unknown) => Number.isInteger(page)) &&
    typeof rule.schema_linked === "boolean" && typeof rule.validator_declared === "boolean" &&
    typeof rule.deferred_metadata === "boolean" &&
    [rule.emitted_condition_count, rule.pending_condition_count, rule.issue_occurrence_count]
      .every(count => Number.isInteger(count) && count >= 0));
}

type Report = {
  draft_id: number;
  binding_fingerprint: string;
  xml_sha256: string;
  fingerprint: string;
  rule_inventory?: unknown;
  scope_inventory?: unknown;
  issue_count: number;
  gaps: Gap[];
  coverage: { complete: false; notes: string[] };
  open_clarifications: number;
  hard_blockers: string[];
};

const gapCellStyle: React.CSSProperties = { whiteSpace: "normal", overflowWrap: "anywhere", verticalAlign: "top" };

export default function PreparationBusinessReview({ draftId, artifact }: { draftId: number; artifact: any }) {
  const bindingFingerprint = artifact.binding_fingerprint;
  const xmlSha256 = artifact.xml_sha256;
  const identity = `${draftId}:${bindingFingerprint}:${xmlSha256}`;
  const activeIdentity = useRef(identity);
  activeIdentity.current = identity;
  const generation = useRef(0);
  const [loaded, setLoaded] = useState<{ identity: string; report: Report } | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    ++generation.current;
    setLoaded(null);
    setLoading(false);
    setError("");
    return () => { ++generation.current; };
  }, [identity]);

  async function load() {
    const request = ++generation.current;
    setLoaded(null);
    setError("");
    setLoading(true);
    try {
      const report: Report = await preparationGet(draftId, "business_review");
      if (request !== generation.current || activeIdentity.current !== identity) return;
      if (report?.draft_id !== draftId || report.binding_fingerprint !== bindingFingerprint ||
          report.xml_sha256 !== xmlSha256 || !Array.isArray(report.gaps) ||
          !Array.isArray(report.hard_blockers) || !Array.isArray(report.coverage?.notes) ||
          typeof report.fingerprint !== "string" || !report.fingerprint ||
          !Number.isInteger(report.issue_count) || report.issue_count < 0) {
        throw new Error("business_review_binding_changed");
      }
      setLoaded({ identity, report });
    } catch {
      if (request === generation.current && activeIdentity.current === identity) {
        setLoaded(null);
        setError("Verslo patikrų sąrašo nepavyko gauti arba įrodymai pasikeitė. Atnaujinkite peržiūrą.");
      }
    } finally {
      if (request === generation.current && activeIdentity.current === identity) setLoading(false);
    }
  }

  const report = loaded?.identity === identity ? loaded.report : null;
  const inventory = report && validRuleInventory(report.rule_inventory) ? report.rule_inventory : null;
  return <section aria-label="Verslo patikrų sąrašas">
    <p>Sąrašas apima sistemos dabar įvardytas patikras. Visų verslo taisyklių aprėptis dar nepatvirtinta.</p>
    <button type="button" disabled={loading} onClick={load}>Rodyti verslo patikrų sąrašą</button>
    {loading ? <p role="status">Įkeliamas verslo patikrų sąrašas…</p> : null}
    {error ? <p role="alert">{error}</p> : null}
    {report ? <div>
      <p>Įvardytų nebaigtų patikrų: {report.gaps.length}. Nustatytų formos klaidų: {report.issue_count}. Neatsakytų patikslinimų: {report.open_clarifications}.</p>
      {report.hard_blockers.length ? <div><h4>Kitos blokuojančios pastabos</h4><ul>
        {report.hard_blockers.map((code, index) => <li key={`${index}:${code}`}>{blockerMessages[code] || "Yra papildoma blokuojanti pastaba; reikia darbuotojo peržiūros."}</li>)}
      </ul></div> : null}
      {report.gaps.length ? <details><summary>Peržiūrėti įvardytas spragas ({report.gaps.length})</summary>
        <div style={{ maxHeight: 420, overflow: "auto" }}><table style={{ width: "100%", tableLayout: "fixed" }}><thead><tr>
          <th style={{ ...gapCellStyle, width: "22%" }}>Patikra</th>
          <th style={{ ...gapCellStyle, width: "18%" }}>Taisyklės pagrindas</th>
          <th style={{ ...gapCellStyle, width: "60%" }}>Priežastis</th>
        </tr></thead><tbody>
          {report.gaps.map((gap, index) => <tr key={gap.gap_id || index}>
            <td style={gapCellStyle}>{gap.label || (gap.kind === "classifier_unavailable" ? "Neprieinamas žinynas" : "Neužbaigta sąlyga")}{gap.classifier_list ? ` · ${gap.classifier_list}` : ""}
              {gap.path ? <details><summary>Techninė lauko vieta</summary>{gap.path}</details> : null}</td>
            <td style={gapCellStyle}>{gap.rules.join(", ") || "—"}{gap.source_pages?.length ? <div>Specifikacijos p. {gap.source_pages.join(", ")}</div> : null}</td>
            <td style={gapCellStyle}>{gap.reason}</td>
          </tr>)}
        </tbody></table></div>
      </details> : null}
      <PreparationScopeInventory value={report.scope_inventory} />
      {inventory ? <details><summary>Taisyklių aprėpties inventorius</summary>
        <p>Šis vietinis katalogo palyginimas nėra išsamus; oficialių šaltinių kilmė nepatvirtinta. Deklaruota arba išvesta taisyklė savaime nereiškia, kad ji pilnai įgyvendinta, pritaikyta ar sėkmingai patikrinta.</p>
        <ul>
          <li>Kataloge aprašytų taisyklių: {inventory.summary.definition_count}</li>
          <li>Su schemos laukais susietų taisyklių: {inventory.summary.schema_linked_rule_count} (ryšių su laukais: {inventory.summary.schema_link_occurrence_count})</li>
          <li>Validatoriaus deklaruotų taisyklių: {inventory.summary.validator_declared_rule_count}</li>
          <li>Faktiškai išvestų laukų sąlygų: {inventory.summary.observed_condition_count}</li>
        </ul>
        <p>Schemos ryšys be validatoriaus deklaracijos neįrodo, kad taisyklė neįgyvendinta: ji gali būti tikrinama kitame sluoksnyje. Šie skaičiai nepatvirtina pilnos verslo taisyklių aprėpties.</p>
        <details><summary>Nesutapusių taisyklių ID</summary><ul>
          {(Object.keys(unmatchedLabels) as (keyof RuleInventory["summary"]["unmatched"])[]).map(key =>
            <li key={key}>{unmatchedLabels[key]}: {inventory.summary.unmatched[key].join(", ") || "nėra"}</li>)}
        </ul></details>
        <details><summary>Peržiūrėti katalogo taisykles ({inventory.rules.length})</summary>
          <div style={{ maxHeight: 420, overflow: "auto" }}><ul>{inventory.rules.map(rule => <li key={rule.rule_id} style={{ overflowWrap: "anywhere" }}>
            <details><summary>{rule.rule_id} · schemos ryšių {rule.schema_links.length}, validatoriaus deklaracija {rule.validator_declared ? "yra" : "nėra"}, išvestų sąlygų {rule.emitted_condition_count}</summary>
              <p>Katalogo aprašas: {rule.definition_text || "kataloge nerastas"}</p>
              {rule.source_pages.length ? <p>Katalogo šaltinio p.: {rule.source_pages.join(", ")}.</p> : null}
              {rule.schema_links.length ? <ul>{rule.schema_links.map((link, index) => <li key={`${link.path}:${index}`}>
                {link.label}{link.source_page ? ` · p. ${link.source_page}` : ""}
                <details><summary>Techninis lauko kelias</summary>{link.path}</details>
              </li>)}</ul> : <p>Schemos laukų ryšių kataloge nerasta.</p>}
              <p>Neužbaigtų sąlygų: {rule.pending_condition_count}; formos pastabų atvejų: {rule.issue_occurrence_count}.</p>
              {rule.deferred_metadata ? <p>Kataloge yra atidėjimo metainformacija. Ji nepatvirtina dabartinės aktyvavimo būsenos.</p> : null}
            </details>
          </li>)}</ul></div>
        </details>
        <details><summary>Techninė katalogo kilmės informacija</summary>
          <p>Profilis: {inventory.profile_id}; profilio kontrolinė suma: {inventory.profile_sha256}; inventoriaus kontrolinė suma: {inventory.inventory_sha256}.</p>
          {typeof inventory.source.version === "string" ? <p>Šaltinio versija: {inventory.source.version}.</p> : null}
          {typeof inventory.source.volume === "string" ? <p>Tomas: {inventory.source.volume}.</p> : null}
          {typeof inventory.source.source_url === "string" ? <p>Šaltinio adresas: {inventory.source.source_url}</p> : null}
        </details>
      </details> : <p>Vietinio taisyklių inventoriaus šiam įrodymui parodyti nepavyko.</p>}
      {report.coverage.notes.length ? <details><summary>Aprėpties pastabos ({report.coverage.notes.length})</summary><ul>
        {report.coverage.notes.map((note, index) => <li key={index}>{note}</li>)}
      </ul></details> : null}
      <PreparationBusinessAssessment key={`${identity}:${report.fingerprint}`} draftId={draftId} artifact={artifact}
        report={report} currentIdentity={identity} />
    </div> : null}
  </section>;
}
