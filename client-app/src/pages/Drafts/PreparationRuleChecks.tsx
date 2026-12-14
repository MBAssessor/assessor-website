import React, { useEffect, useState } from "react";

const statuses = { pending: "Neužbaigta patikra", required: "Privalomas pagal šią sąlygą",
  forbidden: "Neleidžiamas pagal šią sąlygą", prohibited: "Neleidžiamas pagal šią sąlygą",
  constraint: "Nustatytas apribojimas", optional: "Neprivalomas pagal šią sąlygą" };
const PAGE_SIZE = 5;

export default function PreparationRuleChecks({ inspection, fingerprint }) {
  const [all, setAll] = useState(false);
  const [page, setPage] = useState(0);
  useEffect(() => { setAll(false); setPage(0); }, [fingerprint]);
  const conditions = Array.isArray(inspection?.field_conditions) ? inspection.field_conditions : [];
  const pending = conditions.filter(row => row.status === "pending");
  const rows = all ? conditions : pending;
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const currentPage = Math.min(page, pages - 1);
  const conditional = inspection?.conditional_checks;
  const classifiers = inspection?.classifier_checks;
  return <section aria-label="Taisyklių ir žinynų patikrų aprėptis" style={{maxWidth:900,overflowWrap:"anywhere"}}>
    <h5>Taisyklių ir žinynų patikrų aprėptis</h5>
    <p>{conditional?.complete === true ? "Šio taisyklių rinkinio sąlygų patikra pažymėta kaip baigta."
      : "Visų sąlyginių taisyklių patikra dar neužbaigta. Vien formos klaidų nebuvimas nepatvirtina deklaracijos teisingumo."}</p>
    <p>Neužbaigtos patikros: {pending.length} sąlygų rezultatų, {conditional?.pending_fields ?? "nežinomas skaičius"} skirtingų laukų vietų. Taisyklių sąrašo dydis nėra sėkmingai patikrintų ar šiai deklaracijai taikomų taisyklių skaičius.</p>
    <p>Sąlygos būsena nurodo lauko privalomumą ar apribojimą. Tai nėra žyma, kad lauko reikšmė teisinga; nustatyti pažeidimai rodomi formos pastabose.</p>
    <p>Vietinė žinynų patikros data: {classifiers?.on || "nenustatyta"}. Patikrintų įrašytų reikšmių: {classifiers?.checked_values ?? "nežinoma"}.</p>
    <p>{classifiers?.unavailable_lists?.length
      ? `Šioje patikroje neprieinami naudoti žinynai: ${classifiers.unavailable_lists.join(", ")}.`
      : "Ši patikra nenurodo neprieinamų naudotų žinynų. Tai nepatvirtina visų žinynų išsamumo ar naujausios redakcijos."} Vietinė data nėra muitinės nustatytos validavimo datos patvirtinimas.</p>
    <button disabled={!all} onClick={() => { setAll(false); setPage(0); }}>Rodyti neužbaigtas sąlygas</button>
    <button disabled={all} onClick={() => { setAll(true); setPage(0); }}>Rodyti visas gautas sąlygas</button>
    {rows.length ? <>
      <p>Rodoma {currentPage * PAGE_SIZE + 1}–{Math.min((currentPage + 1) * PAGE_SIZE, rows.length)} iš {rows.length} rezultatų.</p>
      <button disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}>Ankstesni sąlygų rezultatai</button>
      <button disabled={currentPage + 1 >= pages} onClick={() => setPage(currentPage + 1)}>Kiti sąlygų rezultatai</button>
      <table style={{width:880,maxWidth:"100%",tableLayout:"fixed"}}><thead><tr><th>Laukas ir vieta</th><th>Sąlygos būsena</th><th>Paaiškinimas</th></tr></thead><tbody>
        {rows.slice(currentPage * PAGE_SIZE, (currentPage + 1) * PAGE_SIZE).map((row,index) => <tr key={`${currentPage}-${index}`}>
          <td>{row.label || "Deklaracijos laukas"}<p>{row.path?.match(/GoodsItem\[(\d+)\]/)
            ? `Prekės pozicija ${row.path.match(/GoodsItem\[(\d+)\]/)[1]}` : "Deklaracijos / siuntos laukas"}</p>
            <details><summary>Lauko vieta ir taisyklės</summary><p>{row.path}</p><p>{row.rules?.join(", ")}</p>
              {row.source_pages?.length ? <p>Šaltinio puslapiai: {row.source_pages.join(", ")}</p> : null}</details></td>
          <td>{statuses[row.status] || "Būsena nenustatyta — reikia peržiūros"}</td><td>{row.reason || "Paaiškinimas nepateiktas; reikia peržiūros."}</td>
        </tr>)}
      </tbody></table>
    </> : <p>{all ? "Sąlygų rezultatų nepateikta." : "Neužbaigtų sąlygų rezultatų šiame atsakyme nėra. Pilnos validacijos tai nepatvirtina."}</p>}
    {conditional?.notes?.length ? <details><summary>Taisyklių rinkinio ribos ir nepatikrintos sritys</summary>
      <ul>{conditional.notes.map((note,index) => <li key={index}>{note}</li>)}</ul></details> : null}
    <p>Ši skiltis parodo jau veikiančių patikrų rezultatus. Ji neįgyvendina naujų taisyklių ir nesuteikia leidimo pateikti deklaraciją.</p>
  </section>;
}
