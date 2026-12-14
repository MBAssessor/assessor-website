import { validApprovalPrerequisites } from '../../approvalPrerequisites';

export default function PreparationApprovalPrerequisites({ value, history, report }: {
  value: unknown; history: any; report: any;
}) {
  if (value === undefined) return <p>Galutinio patvirtinimo prielaidų suvestinė negauta. Atnaujinkite peržiūrą.</p>;
  if (!validApprovalPrerequisites(value, history, report))
    return <p role="alert">Galutinio patvirtinimo prielaidų patikrinti nepavyko. Deklaracija nepatvirtinta.</p>;
  const gate = value as any;
  return <section aria-label="Galutinio patvirtinimo prielaidos">
    <h5>Žinomų spragų įvertinimai ir galutinio patvirtinimo prielaidos</h5>
    <p>Įregistruoti teigiami įvertinimai: {gate.counts.registered_positive} iš {gate.counts.total}.
      {" "}Netenkinamos sąlygos: {gate.counts.failed}; nenustatyta: {gate.counts.unresolved};
      {" "}be aktualaus įvertinimo: {gate.counts.unassessed}.</p>
    <p>Šie skaičiai rodo darbuotojo įrašytus rezultatus. Jie nepatvirtina taisyklės galiojimo ar išorinio registro fakto.</p>
    <p>Galutinis parengimo patvirtinimas neprieinamas. Reikia patvirtinto pilno taikomų prievolių sąrašo ir jų taikymo šiai deklaracijai įvertinimo.
      Visos nustatytos klaidos, neatitikimai ir neatsakyti klausimai lieka blokuojantys. Siuntimas muitinei yra atskiras veiksmas.</p>
  </section>;
}
