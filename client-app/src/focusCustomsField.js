// UI navigation only; never mutate declaration data.
export function focusCustomsField(form,path){
 const element=form?.querySelector('#'+CSS.escape('field-'+path));
 if(!element)return false;
 let parent=element;
 while(parent&&parent!==form){if(parent.tagName==='DETAILS')parent.open=true;parent=parent.parentElement}
 form.querySelectorAll('[data-navigation-target]').forEach(n=>n.removeAttribute('data-navigation-target'));
 element.setAttribute('data-navigation-target','true');
 element.scrollIntoView({block:'center'});
 const input=Array.from(element.querySelectorAll('input:not(:disabled):not([type="hidden"]),select:not(:disabled),textarea:not(:disabled)')).find(n=>!n.closest('[hidden]')&&n.getClientRects().length);
 (input||element).focus({preventScroll:true});
 return true;
}
