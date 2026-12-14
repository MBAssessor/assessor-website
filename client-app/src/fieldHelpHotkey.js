// First explicitly identified EX F2 field, not an inferred all-field binding.
export function fieldHelpHotkeyAllowed(spec, schema) {
 return spec?.id==='ex-ie515-3.10' && spec?.mode==='new_declaration'
  && schema?.path==='IE515.Declaration.GoodsShipment.Consignment.Consignee.name';
}
