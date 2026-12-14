import React from 'react';

export default function ExNativeProfileSummary(){
 return <details className="bd-result"><summary>Blanko laukų paaiškinimas</summary>
  <p>Nuoroda į apžiūrėtą Avildos eksporto blanką su papildomais lapais. Mūsų sistemoje laukų taikymą nustato deklaracijos duomenys ir pildymo taisyklės.</p>
  <ul>
   <li>Šalių kodai pildomi 15a ir 17a laukeliuose. Atskiri 15 ir 17 pavadinimų langeliai šiame Avildos blanke neaktyvūs.</li>
   <li>12 ir 45 duomenų langeliai neaktyvūs, bet jų MĮF langai pasiekiami.</li>
   <li>23 kursas, 42 prekės kaina ir 44 dokumentai šiame profilyje redaguojami.</li>
  </ul>
  <p>Jau įrašytos neaktyvių laukų reikšmės išsaugomos.</p>
 </details>;
}
