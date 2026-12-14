import WorkspaceDesktop from './WorkspaceDesktop';
import React,{useEffect,useRef,useState} from 'react';
import {Link,useLocation,useNavigate} from 'react-router-dom';
import {useAuth} from './auth';
import {EX_COPY_ACTIONS,canOpenExCopy,openExCopy,exCopyAvailability} from './exBlankActions';
import {CUSTOMS_SAVE_LABEL,customsSaveState,requestCustomsSave,handleCustomsSaveKey} from './customsSaveActions';
import './DesktopShell.css';

const staff=['admin','manager'];
export const desktopMenus=[
 {label:'Dokumentas',items:[['Nauja deklaracija','/declarations/new'],['Išsaugoti į archyvą',null,null,null,'save'],['Peržiūrėti deklaracijos XML','/declarations/xml'],['Deklaracijų archyvas','/records-archive'],['Užsakymai','/orders']]},
 {label:'XML/PMF',items:[['Peržiūrėti XML','/declarations/xml'],['PMF – dar neprijungta',null]]},
 {label:'Pildymas',items:[['Nauja deklaracija','/declarations/new'],['Tęsti išsaugotą deklaraciją','/records-archive'],...EX_COPY_ACTIONS.map(action=>[action.label,null,null,action.mode])]},
 {label:'PN',items:[['Prekių kodų ir kitų klasifikatorių žinynai','/reference-data'],['Kombinuotosios nomenklatūros medis – dar neprijungta',null],['TARIC nomenklatūros medis – dar neprijungta',null]]},
 {label:'Info',items:[['Žinynai ir klasifikatoriai','/reference-data'],['Organizacijų registras','/parties'],['Muitinės pranešimai ir ryšys','/admin/submissions-monitor',staff]]},
 {label:'Parametrai',items:[['Pagrindiniai parametrai','/declaration-parameters',staff],['Sertifikatai ir pasirašymas','/admin/bap-certificates',staff],['Pašto dėžutės','/admin/imap-mailboxes',staff],['Sistemos būklė','/admin/system-health',['admin']]]},
 {label:'Archyvas',items:[['Visos deklaracijos','/records-archive'],['Importas (IM)','/records-archive?type=IM'],['Eksportas (EX)','/records-archive?type=EX'],['Tranzitas (TR)','/records-archive?type=TR'],['TIR dokumentai','/records-archive?type=TIR'],['Laikinasis saugojimas (LS)','/records-archive?type=LSD'],['Transporto dokumentai (CMR)','/records-archive?type=CMR']]},
 {label:'Programos',items:[['EM-Vartai','/admin/submissions-monitor',staff]]},
 {label:'Darbo valdymas',items:[['Dokumentų juodraščiai','/drafts',staff],['Paruošti dokumentų juodraštį','/drafts/new',staff],['Projektai','/projects'],['Užsakymai','/orders'],['Klientai','/clients',staff],['Klientų kontaktai','/admin/client-contacts',staff],['Klientų el. paštas','/admin/client-emails',staff],['Gauti laiškai','/admin/inbound-messages',staff],['Apskaitos eksportas','/admin/accounting-export',['admin']]]},
 {label:'Kita',items:[['Sistemos būklė','/admin/system-health',['admin']],['DB priežiūra – atliekama serveryje',null],['Ankstesnės programos importas – dar neprijungta',null],['ICS2 pranešimai – dar neprijungta',null]]},
 {label:'Pagalba',items:[['Darbo aplinkos vadovas','/workspace-help']]},
];
export function workspaceTitle(path,search=''){
 const target=path+search;
 for(const menu of desktopMenus)for(const [label,to] of menu.items)if(to===target)return label;
 if(path==='/')return 'Darbo aplinka';
 if(path==='/login')return 'Prisijungimas';
 if(path.startsWith('/orders/'))return 'Užsakymas';
 if(path.startsWith('/projects/'))return 'Projektas';
 if(path.startsWith('/records/'))return 'Deklaracija';
 if(path.startsWith('/drafts/'))return 'Dokumento juodraštis';
 return 'Darbo langas';
}
export default function DesktopShell({children}){return <WorkspaceDesktop menus={desktopMenus} titleFor={workspaceTitle} copyAdapter={{available:exCopyAvailability,open:openExCopy}}>{children}</WorkspaceDesktop>;}

export function WorkspaceHelp(){return <article><h1>Darbo aplinkos vadovas</h1><p>Iki 8 darbo langų: viršutinė juosta leidžia perjungti dokumentus, laiškus ir žurnalus, išlaikant įvestį bei filtrus. Uždarant pakeistą langą prašoma patvirtinti; vykstant įrašymui reikia palaukti. Perkrovus naršyklės puslapį neišsaugota įvestis neatkuriama.</p><dl>
 <dt>Dokumentas → Nauja deklaracija</dt><dd>Pasirinkite muitinės formą. Pildykite dalimis ir išsaugokite juodraštį. LRN suteikiamas išsaugant.</dd>
 <dt>Archyvas</dt><dd>Pasirinkite dokumentų tipą, suraskite įrašą ir atverkite jį. Juodraščio blanke pasirinkite „Tęsti pildymą“.</dd>
 <dt>Info</dt><dd>Čia rasite klasifikatorius ir bendrą organizacijų registrą (siuntėjus, gavėjus, vežėjus). Lauko kodą taip pat galite pasirinkti tiesiogiai blanke.</dd>
 <dt>Programos → EM-Vartai</dt><dd>Muitinės ryšio patikra, pateikimai ir atsakymai. Prisijungimas prie Web Assessor savaime nepatvirtina ryšio su muitine.</dd>
 <dt>Darbo valdymas</dt><dd>Projektai, užsakymai, klientai, gaunami laiškai, dokumentų paruošimo juodraščiai ir apskaitos eksportas.</dd>
 <dt>Parametrai</dt><dd>Pagrindiniai parametrai yra visų dokumentų ir teikiamų duomenų tipų šablonų bei pasirenkamų funkcijų valdymo vieta. Šiuo metu įgyvendintos EX/IE515 procedūrų nuostatos; kitų tipų galimybės prijungiamos atskirai. Nuostatas aiškiai pritaikykite naujam tuščiam dokumentui; išsaugoti dokumentai, importai ir kopijos automatiškai nekeičiami. Sertifikatai, pašto dėžutės ir sistemos būklė prieinami pagal jūsų paskyros teises.</dd>
 </dl><p>Pilkas pradinis langas yra tuščia darbo sritis. Meniu atveria esamas sistemos funkcijas. Pilki neaktyvūs veiksmai dar neprijungti.</p></article>}
