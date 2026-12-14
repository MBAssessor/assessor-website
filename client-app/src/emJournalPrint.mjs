export const defaultPrintSettings=()=>({paper:'A4',orientation:'landscape',lines:true,header_size:8,body_size:8,header_bold:false,header_italic:false,header_underline:false,header_align:'left',body_bold:false,body_italic:false,body_underline:false,body_align:'left',margin_top:10,margin_bottom:10,margin_left:10,margin_right:10,show_datetime:true,show_title:false,title:'',page_numbers:false,repeat_headers:false});
export function validatePrintSettings(value){
 const defaults=defaultPrintSettings();
 const optional=['page_numbers','repeat_headers'];
 if(!value||typeof value!=='object'||Object.keys(value).some(k=>!Object.hasOwn(defaults,k))||Object.keys(defaults).some(k=>!optional.includes(k)&&!Object.hasOwn(value,k)))throw Error('Netaisyklingos spausdinimo parinktys.');
 for(const key of Object.keys(defaults)){
  if(!Object.hasOwn(value,key))continue;
  const v=value[key];let ok;
  if(typeof defaults[key]==='boolean')ok=typeof v==='boolean';
  else if(key.startsWith('margin_'))ok=Number.isInteger(v)&&v>=0&&v<=50;
  else if(key.endsWith('_size'))ok=Number.isInteger(v)&&v>=6&&v<=24;
  else if(key.endsWith('_align'))ok=['left','center','right'].includes(v);
  else if(key==='paper')ok=['A4','A3'].includes(v);
  else if(key==='orientation')ok=['portrait','landscape'].includes(v);
  else ok=typeof v==='string'&&v.length<=160&&!/[\x00-\x1f]/.test(v);
  if(!ok)throw Error('Netaisyklingos spausdinimo parinktys.');
 }
 if(value.page_numbers&&value.margin_bottom<10)throw Error('Puslapių numeriams reikia bent 10 mm apatinės paraštės.');
 return {...value};
}
const escape=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function captureJournalTable(doc){
 const table=doc.querySelector('.em-journal .em-configurable-table');
 if(!table)throw Error('Pirmiausia įkelkite žurnalo lentelę.');
 return {headers:[...table.querySelectorAll('thead th')].map(c=>c.textContent),rows:[...table.querySelectorAll('tbody tr')].map(r=>[...r.cells].map(c=>c.innerText))};
}
export function buildJournalPrint(table,options,now=new Date()){
 const p={...defaultPrintSettings(),...validatePrintSettings(options)};
 if(!table.headers.length||!table.rows.length||table.rows.some(r=>r.length!==table.headers.length))throw Error('Nėra spausdintinų eilučių.');
 const layout={...p,title:'',show_title:false};
 const stylesheet='/api/v1/admin/em_journal/print_styles?layout='+encodeURIComponent(JSON.stringify(layout));
 const heading=(p.show_title?`<h1>${escape(p.title)}</h1>`:'')+(p.show_datetime?`<aside>${escape(now.toLocaleString('lt-LT'))}</aside>`:'');
 const repeated=p.repeat_headers&&heading?`<tr class="em-print-running-header"><th colspan="${table.headers.length}">${heading}</th></tr>`:'';
 return `<!doctype html><html lang="lt"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'self'; img-src 'none'"><title>EM žurnalo spaudinys</title><link rel="stylesheet" href="${escape(stylesheet)}"></head><body>${p.repeat_headers?'':heading}<table><thead>${repeated}<tr>${table.headers.map(h=>`<th scope="col">${escape(h)}</th>`).join('')}</tr></thead><tbody>${table.rows.map(row=>'<tr>'+row.map(c=>'<td>'+escape(c)+'</td>').join('')+'</tr>').join('')}</tbody></table></body></html>`;
}
export function printJournalPage(doc,options){
 return printJournalTable(doc,captureJournalTable(doc),options);
}
export function printJournalTable(doc,table,options){
 const html=buildJournalPrint(table,options),frame=doc.createElement('iframe');
 frame.title='EM žurnalo spausdinimas';frame.setAttribute('sandbox','allow-same-origin allow-modals');frame.style.cssText='position:fixed;width:1px;height:1px;bottom:0;border:0';
 frame.onload=async()=>{try{await frame.contentDocument.fonts.ready;frame.contentWindow.addEventListener('afterprint',()=>frame.remove(),{once:true});frame.contentWindow.focus();frame.contentWindow.print();}catch{frame.remove();}};
 frame.srcdoc=html;doc.body.appendChild(frame);setTimeout(()=>frame.remove(),60000);
}
