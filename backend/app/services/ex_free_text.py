"""iMDAS 3.10 R580LT/R596LT, I pp27-28 / III pp425,427-428.

No normalization or replacement of entered/original text. XML escaping is a
separate serialization concern. 280 is the local proposal limit, not a claim
that the official DescriptionOfGoodsST XSD maxLength512 has changed.
"""
import re
EXTRA=frozenset('ĄąČčĘęĖėĮįŠšŲųŪūŽž„”€—')
def text_issues(value, *, limit=None):
 if not isinstance(value,str):return ['text_type']
 issues=[]
 if not value or value!=value.strip():issues.append('R580LT')
 if any(not (' ' <= c <= '~' or c in EXTRA) for c in value):issues.append('R596LT_alphabet')
 if any(not ('0'<=m[1]<='9') for m in re.finditer(r'(.)\1{7,}',value)):issues.append('R596LT_repetition')
 if limit is not None and len(value)>limit:issues.append('text_length')
 return issues
def require_description_text(value):
 issues=text_issues(value,limit=280)
 if issues:raise ValueError('description_customs_text_invalid:'+','.join(issues))
 return value
