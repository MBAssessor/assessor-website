const originalSourceErrors = new Set([
  "inbound_raw_eml_required",
  "inbound_raw_eml_unsafe",
  "inbound_raw_eml_unsafe_or_missing",
  "inbound_raw_eml_size_invalid",
  "inbound_body_missing",
]);

export function preparationEvidenceErrorText(err) {
  if (err?.status === 403) return "Šios bylos arba šaltinio peržiūra neleidžiama.";
  if (err?.status === 409) return "Duomenys arba jų versija pasikeitė. Atnaujinkite peržiūrą; patikrinkite atsakymo šaltinį ir deklaracijos versiją.";
  const errors = err?.detail?.errors;
  if (err?.status === 422 && Array.isArray(errors) && errors.length > 0 &&
      errors.every(code => typeof code === "string" && originalSourceErrors.has(code))) {
    return "Originalus laiškas nepasiekiamas arba jo patikra nepraėjo. Šios bylos patikslinimai sustabdyti; reikia patikrinti originalą.";
  }
  return "Veiksmas nepavyko. Patikrinkite privalomus laukus, laiško ištrauką ir dokumentų atitikimą.";
}
