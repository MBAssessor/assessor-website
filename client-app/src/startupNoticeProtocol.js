export function noticeOwner(me){return me?.id&&me?.client_id?`${me.client_id}:${me.id}`:'';}

export function validateNoticeBatch(value,me,deliveryId){
 if(!value||value.contract_version!==1||value.actor_id!==me.id||value.client_id!==me.client_id||value.delivery_id!==deliveryId||!Array.isArray(value.items)||value.items.length>20)throw new Error('Naujienų atsakymas neatitinka prisijungusio darbuotojo.');
 const ids=new Set();
 for(const n of value.items){
  if(!n||!/^([a-f0-9]{64})$/.test(n.id)||ids.has(n.id)||typeof n.title!=='string'||typeof n.message!=='string'||!['release','source_change'].includes(n.kind))throw new Error('Netinkamas naujienų atsakymas.');
  if(n.source_url){const u=new URL(n.source_url);if(u.protocol!=='https:'||!['www.e-tar.lt','eur-lex.europa.eu','publications.europa.eu','mano.muitine.lt'].includes(u.hostname)||u.username||u.password)throw new Error('Netinkama naujienos šaltinio nuoroda.');}
  ids.add(n.id);
 }
 return value;
}

export function displayedPayload(batch,me){return {delivery_id:batch.delivery_id,expected_actor_id:me.id,expected_client_id:me.client_id,notice_ids:batch.items.map(n=>n.id)};}
