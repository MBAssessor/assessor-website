import React from 'react';

// No canonical field id, value binding or change handler: this cell is presentation only.
export default function InactiveDeclarationField({tag,label,spec}){
 return <div className="customs-field customs-field-inactive" data-inactive-tag={tag}>
  <label>{label}<input disabled value="" readOnly aria-label={label+' – netaikoma '+spec.record_type}/></label>
  <small>Netaikoma {spec.record_type} · {spec.message}</small>
 </div>;
}
