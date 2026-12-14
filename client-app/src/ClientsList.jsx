import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { useNavigate } from 'react-router-dom';
import { useAuth } from "./auth";
import ClientAccountsPanel from "./ClientAccountsPanel";

function emptyForm() {
  return {
    name: "",
    company_code: "",
    vat_code: "",
    eori_code: "",
    address: "",
    city: "",
    country_code: "LT",
    postal_code: "",
    broker_contract_no: "",
    broker_contract_date: "", // YYYY-MM-DD
  };
}

function isValidYYYYMMDD(value) {
  const v = (value || "").trim();
  if (!v) return true;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(v)) return false;

  const [y, m, d] = v.split("-").map((x) => Number(x));
  if (m < 1 || m > 12) return false;
  if (d < 1 || d > 31) return false;

  const dt = new Date(Date.UTC(y, m - 1, d));
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

function normalizeCode(v) {
  return (v || "").trim().toUpperCase();
}

// EU VAT: 2 letters + 2–12 alphanumerics
function isValidVatEu(vat) {
  const v = normalizeCode(vat);
  if (!v) return true;
  if (!/^[A-Z]{2}[A-Z0-9]{2,12}$/.test(v)) return false;
  if (v.startsWith("LT")) return /^LT\d{9,12}$/.test(v);
  return true;
}

// EU EORI: 2 letters + up to 15 alphanumerics
function isValidEoriEu(eori) {
  const v = normalizeCode(eori);
  if (!v) return true;
  if (!/^[A-Z]{2}[A-Z0-9]{3,15}$/.test(v)) return false;
  if (v.startsWith("LT")) return /^LT\d{9,12}$/.test(v);
  return true;
}

function isValidCompanyCodeGeneric(cc) {
  const v = (cc || "").trim();
  if (!v) return true;
  return /^[A-Z0-9\-\/\. ]{3,32}$/i.test(v);
}

function validateClientForm(form) {
  const f = form || emptyForm();
  const errors = {};

  const name = (f.name || "").trim();
  if (!name) errors.name = "Name is required.";

  const city = (f.city || "").trim();
  if (!city) errors.city = "City is required.";

  const cc = normalizeCode(f.country_code);
  if (!cc || !/^[A-Z]{2}$/.test(cc)) errors.country_code = "Country code is required (2 letters), e.g. LT.";

  const pc = (f.postal_code || "").trim();
  if (!pc) errors.postal_code = "Postal code is required.";
  else if (!/^\d{5}$/.test(pc)) errors.postal_code = "Postal code must be 5 digits (LT), e.g. 13249.";

  const contractNo = (f.broker_contract_no || "").trim();
  if (!contractNo) errors.broker_contract_no = "Broker contract no is required.";

  const date = (f.broker_contract_date || "").trim();
  if (!date) errors.broker_contract_date = "Broker contract date is required.";
  else if (!isValidYYYYMMDD(date)) errors.broker_contract_date = "Date must be valid YYYY-MM-DD.";

  const companyCode = (f.company_code || "").trim();
  if (companyCode && !isValidCompanyCodeGeneric(companyCode)) errors.company_code = "Company code format looks invalid.";

  const vat = normalizeCode(f.vat_code);
  if (vat && !isValidVatEu(vat)) errors.vat_code = "VAT should look like CC + alphanumerics. For LT: LT + digits.";

  const eori = normalizeCode(f.eori_code);
  if (eori && !isValidEoriEu(eori)) errors.eori_code = "EORI should look like CC + alphanumerics. For LT: LT + digits.";

  return errors;
}

function hasErrors(errObj) {
  return errObj && Object.keys(errObj).length > 0;
}

function FieldError({ msg }) {
  if (!msg) return null;
  return <div style={{ marginTop: 6, fontSize: 12, color: "#991b1b" }}>{msg}</div>;
}

function Field({ label, required, children }) {
  return (
    <div>
      <div style={{ fontSize: 12, opacity: 0.85, marginBottom: 6 }}>
        {label} {required ? <span style={{ color: "#991b1b" }}>*</span> : null}
      </div>
      {children}
    </div>
  );
}

export default function ClientsList() {
  const navigate = useNavigate();
  const { me } = useAuth();
  const isAdminOrManager = me && (me.role_name === "admin" || me.role_name === "manager");
  const canUsePage = useMemo(() => isAdminOrManager, [isAdminOrManager]);

  const [clients, setClients] = useState([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState("");

  const [search, setSearch] = useState("");

  const [createForm, setCreateForm] = useState(emptyForm());
  const [creating, setCreating] = useState(false);
  const [accountClient, setAccountClient] = useState(null);

  const createErrors = useMemo(() => validateClientForm(createForm), [createForm]);

  const load = useCallback(async () => {
    setErr("");
    setLoading(true);
    try {
      const data = await api("/api/admin/clients");
      setClients(Array.isArray(data) ? data : []);
    } catch (e) {
      setErr(e.message || String(e));
      setClients([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const filteredClients = useMemo(() => {
    const q = (search || "").trim().toLowerCase();
    if (!q) return clients;
    return clients.filter((c) => {
      const name = (c.name || "").toLowerCase();
      const cc = (c.company_code || "").toLowerCase();
      return name.includes(q) || cc.includes(q);
    });
  }, [clients, search]);

  async function createClient(e) {
    e.preventDefault();
    if (hasErrors(createErrors)) {
      setErr("Fix validation errors in the form.");
      return;
    }

    setCreating(true);
    setErr("");
    try {
      const payload = {
        ...createForm,
        name: (createForm.name || "").trim(),
        vat_code: normalizeCode(createForm.vat_code),
        eori_code: normalizeCode(createForm.eori_code),
        broker_contract_date: (createForm.broker_contract_date || "").trim(),
        company_code: (createForm.company_code || "").trim(),
        city: (createForm.city || "").trim(),
        country_code: normalizeCode(createForm.country_code),
        postal_code: (createForm.postal_code || "").trim(),
      };
      await api("/api/admin/clients", { method: "POST", body: JSON.stringify(payload) });
      setCreateForm(emptyForm());
      await load();
    } catch (e2) {
      setErr(e2.message || String(e2));
    } finally {
      setCreating(false);
    }
  }

  function goToWhitelistEmails(clientId) {
    navigate(`/admin/client-emails?client_id=${encodeURIComponent(String(clientId))}`);
  }

  function goToContacts(clientId) {
    navigate(`/admin/client-contacts?client_id=${encodeURIComponent(String(clientId))}`);
  }

  if (!canUsePage) {
    return (
      <div style={{ padding: 16 }}>
        <h2>Clients</h2>
        <div style={{ padding: 12, background: "#ffecec", border: "1px solid #f5b5b5" }}>
          Forbidden: only admin/manager can access this page.
        </div>
      </div>
    );
  }

  return (
    <div style={{ padding: 16, maxWidth: 1100, background: "#f2f5f7", color: "#202a30", minHeight: "100vh" }}>
      <h2 style={{ marginTop: 0 }}>Clients</h2>
      {accountClient && <ClientAccountsPanel key={accountClient.id} client={accountClient} me={me} onClose={() => setAccountClient(null)} />}

      {err ? (
        <div style={{ padding: 12, background: "#fee2e2", border: "1px solid #c98787", marginBottom: 12 }}>
          <b>Error:</b> {err}
        </div>
      ) : null}

      <form
        onSubmit={createClient}
        style={{ padding: 12, border: "1px solid #aeb8bf", borderRadius: 8, background: "#ffffff", marginBottom: 16 }}
      >
        <div style={{ fontWeight: 800, marginBottom: 10 }}>Create client</div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
          <Field label="Name" required>
            <input
              value={createForm.name}
              onChange={(e) => setCreateForm((p) => ({ ...p, name: e.target.value }))}
              placeholder="Name *"
              style={{ padding: 10, width: "100%" }}
            />
            <FieldError msg={createErrors.name} />
          </Field>

          <Field label="Company code">
            <input
              value={createForm.company_code}
              onChange={(e) => setCreateForm((p) => ({ ...p, company_code: e.target.value }))}
              placeholder="Company code"
              style={{ padding: 10, width: "100%" }}
            />
            <FieldError msg={createErrors.company_code} />
          </Field>

          <Field label="VAT code">
            <input
              value={createForm.vat_code}
              onChange={(e) => setCreateForm((p) => ({ ...p, vat_code: e.target.value }))}
              placeholder="VAT code"
              style={{ padding: 10, width: "100%" }}
            />
            <FieldError msg={createErrors.vat_code} />
          </Field>

          <Field label="EORI code">
            <input
              value={createForm.eori_code}
              onChange={(e) => setCreateForm((p) => ({ ...p, eori_code: e.target.value }))}
              placeholder="EORI code"
              style={{ padding: 10, width: "100%" }}
            />
            <FieldError msg={createErrors.eori_code} />
          </Field>

          <Field label="Address">
            <input
              value={createForm.address}
              onChange={(e) => setCreateForm((p) => ({ ...p, address: e.target.value }))}
              placeholder="Address"
              style={{ padding: 10, width: "100%" }}
            />
          </Field>

          <Field label="City" required>
            <input
              value={createForm.city}
              onChange={(e) => setCreateForm((p) => ({ ...p, city: e.target.value }))}
              placeholder="City"
              style={{ padding: 10, width: "100%" }}
            />
            <FieldError msg={createErrors.city} />
          </Field>

          <Field label="Country code" required>
            <input
              value={createForm.country_code}
              onChange={(e) => setCreateForm((p) => ({ ...p, country_code: e.target.value }))}
              placeholder="LT"
              style={{ padding: 10, width: "100%" }}
            />
            <FieldError msg={createErrors.country_code} />
          </Field>

          <Field label="Postal code" required>
            <input
              value={createForm.postal_code}
              onChange={(e) => setCreateForm((p) => ({ ...p, postal_code: e.target.value }))}
              placeholder="13249"
              style={{ padding: 10, width: "100%" }}
            />
            <FieldError msg={createErrors.postal_code} />
          </Field>

          <Field label="Broker contract no" required>
            <input
              value={createForm.broker_contract_no}
              onChange={(e) => setCreateForm((p) => ({ ...p, broker_contract_no: e.target.value }))}
              placeholder="Broker contract no *"
              style={{ padding: 10, width: "100%" }}
            />
            <FieldError msg={createErrors.broker_contract_no} />
          </Field>

          <Field label="Broker contract date" required>
            <input
              type="date"
              value={createForm.broker_contract_date}
              onChange={(e) => setCreateForm((p) => ({ ...p, broker_contract_date: e.target.value }))}
              style={{ padding: 10, width: "100%" }}
            />
            <FieldError msg={createErrors.broker_contract_date} />
          </Field>
        </div>

        <div style={{ marginTop: 10, display: "flex", gap: 10 }}>
          <button type="submit" disabled={creating || hasErrors(createErrors)} style={{ padding: "10px 14px" }}>
            {creating ? "Creating..." : "Create"}
          </button>
          <button type="button" onClick={load} disabled={loading} style={{ padding: "10px 14px" }}>
            Refresh
          </button>
        </div>
      </form>

      <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 10 }}>
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search by name or company code..."
          style={{
            padding: 10,
            width: "min(520px, 100%)",
            border: "1px solid #aeb8bf",
            borderRadius: 8,
            background: "#ffffff",
            color: "#202a30",
          }}
        />
        <div style={{ opacity: 0.8, fontSize: 12 }}>
          Showing {filteredClients.length} / {clients.length}
        </div>
        {search.trim() ? (
          <button type="button" onClick={() => setSearch("")} style={{ padding: "8px 10px" }}>
            Clear
          </button>
        ) : null}
      </div>

      {loading ? (
        <div>Loading...</div>
      ) : (
        <table width="100%" cellPadding="10" style={{ borderCollapse: "collapse" }}>
          <thead>
            <tr style={{ textAlign: "left", borderBottom: "1px solid #aeb8bf", color: "#26343c" }}>
              <th>ID</th>
              <th>Name</th>
              <th>Company</th>
              <th>VAT</th>
              <th>EORI</th>
              <th>Contract</th>
              <th style={{ width: 260 }}></th>
            </tr>
          </thead>
          <tbody>
            {filteredClients.map((c) => (
              <tr key={c.id} style={{ borderBottom: "1px solid #aeb8bf" }}>
                <td>{c.id}</td>
                <td>
                  <div style={{ fontWeight: 800 }}>{c.name}</div>
                  <div style={{ opacity: 0.8, fontSize: 12 }}>{c.address || ""}</div>
                </td>
                <td>{c.company_code || ""}</td>
                <td>{c.vat_code || ""}</td>
                <td>{c.eori_code || ""}</td>
                <td>
                  <div>{c.broker_contract_no || ""}</div>
                  <div style={{ opacity: 0.8, fontSize: 12 }}>{c.broker_contract_date || ""}</div>
                </td>
                <td>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                    <button type="button" onClick={() => goToWhitelistEmails(c.id)} style={{ padding: "8px 10px" }}>
                      Whitelist emails
                    </button>
                    <button type="button" onClick={() => goToContacts(c.id)} style={{ padding: "8px 10px" }}>
                      Contacts
                    </button>
                    {me?.role_name === 'admin' && <button type="button" disabled={accountClient !== null} onClick={() => setAccountClient(c)} style={{ padding: "8px 10px" }}>
                      Prisijungimo paskyros
                    </button>}
                  </div>
                </td>
              </tr>
            ))}
            {filteredClients.length === 0 ? (
              <tr>
                <td colSpan="7" style={{ opacity: 0.7 }}>
                  No clients.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      )}
    </div>
  );
}
