export function goodsUnitDay(now = new Date()) {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}
export function goodsUnitFilter(code, rows, units) {
  if (!/^\d{8}(\d{2})?$/.test(code || '')) return {items:[],notice:'TODO — pirmiausia patikslinkite 8 arba 10 skaitmenų prekės kodą.'};
  const matching=rows.filter(row=>row.selectable===true&&row.code===code.slice(0,8)), codes=new Set(matching.map(row=>row.unit));
  if(codes.size!==1||![...codes].every(unit=>/^[A-Z0-9]{3,4}$/.test(unit||''))) return {items:[],notice:'TODO — KN apskaitos vieneto susiejimas nerastas arba nevienareikšmis.'};
  const matches=units.filter(row=>row.code===[...codes][0]);
  if(matches.length!==1)return {items:[],notice:'TODO — KN vieneto kodo nepavyko vienareikšmiškai patikrinti vienetų žinyne.'};
  return {items:matches,notice:''};
}
export async function loadGoodsUnitChoices(api, code, country, day, signal) {
  if(!/^\d{8}(\d{2})?$/.test(code||''))return goodsUnitFilter(code,[],[]);
  let rows=[],sourceKey='',sourceNotice='';
  for(let offset=0;offset<=20000;){
    const response=await api('/api/reference-data/ex-commodity-codes?'+new URLSearchParams({q:code.slice(0,8),parent:'',offset:String(offset),limit:'50',expanded:'false'}),{signal});
    const key=JSON.stringify(response.source||null);
    if(!Array.isArray(response.items)||response.offset!==offset||sourceKey&&sourceKey!==key)throw new Error('KN žinyno atsakymas pasikeitė arba nepatvirtintas.');
    sourceKey=key;sourceNotice=response.source?.notice||'';rows.push(...response.items);
    if(response.next_offset==null)break;
    if(!Number.isSafeInteger(response.next_offset)||response.next_offset<=offset||response.next_offset>20000||!response.items.length)throw new Error('KN žinyno sąrašas nepilnas — pasirinkimas sustabdytas.');
    offset=response.next_offset;
  }
  const candidates=rows.filter(row=>row.selectable===true&&row.code===code.slice(0,8)),primary=new Set(candidates.map(row=>row.unit));
  const unit=primary.size===1?[...primary][0]:null;
  if(typeof unit!=='string'||!/^[A-Z0-9]{3,4}$/.test(unit))return goodsUnitFilter(code,rows,[]);
  const units=[];let fingerprint='',version='';
  for(let offset=0;offset<=10000;offset+=50){
    const response=await api('/api/reference-data/lists/23CMP?'+new URLSearchParams({q:unit,on:day,include_expired:'false',offset:String(offset)}),{signal});
    const key=JSON.stringify(response.list);
    if(response.list?.id!=='23CMP'||response.on!==day||!Array.isArray(response.items)||typeof response.has_more!=='boolean'||fingerprint&&fingerprint!==key)throw new Error('Vienetų žinyno atsakymas pasikeitė arba nepatvirtintas.');
    fingerprint=key;version=response.list.version;units.push(...response.items.filter(row=>(!row.valid_from||row.valid_from<=day)&&(!row.valid_to||row.valid_to>=day)));
    if(!response.has_more)return {...goodsUnitFilter(code,rows,units),day,version,sourceNotice};
    if(!response.items.length)break;
  }
  throw new Error('Vienetų žinyno sąrašas nepilnas — pasirinkimas sustabdytas.');
}
