// XSD date/dateTime text: preserve explicit offsets; never invent today's date.
export function temporalParts(value, kind='dateTime') {
  const m=String(value||'').match(kind==='date'
    ? /^(\d{4}-\d{2}-\d{2})(Z|[+-]\d{2}:\d{2})?$/
    : /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2}(?:\.\d+)?)(Z|[+-]\d{2}:\d{2})?$/);
  return m ? {date:m[1],time:kind==='date'?'':m[2],zone:(kind==='date'?m[2]:m[3])||''}
    : {date:'',time:'',zone:''};
}
export function composeTemporal({date,time='',zone=''},kind='dateTime') {
  const m=date.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if(!m)throw new Error('Pasirinkite datą.');
  const [,y,mo,d]=m.map(Number),leap=y%4===0&&(y%100!==0||y%400===0);
  if(y<1||mo<1||mo>12||d<1||d>[31,leap?29:28,31,30,31,30,31,31,30,31,30,31][mo-1])throw new Error('Data netaisyklinga.');
  if(zone&&!/^(Z|[+-](?:0\d|1[0-3]):[0-5]\d|[+-]14:00)$/.test(zone))throw new Error('Laiko juosta netaisyklinga.');
  if(kind==='date')return date+zone;
  if(/^\d{2}:\d{2}$/.test(time))time+=':00';
  if(!/^(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?$/.test(time))throw new Error('Nurodykite laiką. Jis automatiškai nespėjamas.');
  return date+'T'+time+zone;
}
