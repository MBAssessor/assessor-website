"""Original numbers stay immutable; iMDAS projection is explicit and conservative.

Pinned iMDAS 3.10 III pp131/144/145 (zero), 514-517 (structured IDs/uniqueness).
Unknown document policies require review rather than inventing an identifier.
"""
from collections import defaultdict
import re

POLICY = 'imdas_document_number_projection_v2'
MAX_REFERENCE_LENGTH = 70
# Reviewed ordinary document types. This is a projection policy, not an upload duty.
FREEFORM = frozenset({('supporting', c) for c in ('N380','N325','N003','C657','9L32')}
                    | {('transport', c) for c in ('N730','N740','N271')})
_COUNTRY_YEAR_NUMBER = r'[A-Z]{2}\.[0-9]{4}\.[0-9]{7}'
STRUCTURED = {
    ('supporting','C644'):r'COI\.'+_COUNTRY_YEAR_NUMBER+r'(?:/[0-9]{1,2})?',
    ('supporting','L100'):r'IMP-[A-Za-z0-9]{4,8}-[A-Za-z0-9]{4}-[0-9]{4}-[0-9]{8}',
    ('supporting','E013'):r'EXP-[A-Za-z0-9]{4,8}-[A-Za-z0-9]{4}-[0-9]{4}-[0-9]{8}',
    **{('supporting',code):prefix+r'\.'+_COUNTRY_YEAR_NUMBER+r'[RV]?'
       for code,prefix in [('C085','CHEDPP'),('C678','CHEDD'),('C640','CHEDA'),('N853','CHEDP'),('C646','NOA')]},
    **{('supporting',code):r'(?:ICGL|ICGS)\.'+_COUNTRY_YEAR_NUMBER+r'[RV]?'
       for code in ('L049','L050','L065')},
    **{('additional',code):r'(?:ICGD\.'+_COUNTRY_YEAR_NUMBER+r'|NA)' for code in ('Y138','Y139')},
    ('additional','Y128'):r'CBAM-[A-Z]{2}-[0-9]{4}-[A-Za-z]{3}[0-9]{11}',
}
UNRESOLVED = frozenset({'TODO','UNKNOWN','NEŽINOMA','?'})


def _base(ref):
    key = (ref.kind, ref.code)
    original = ref.number
    if original in UNRESOLVED:
        raise ValueError('document_number_unresolved')
    if key in STRUCTURED:
        if re.fullmatch(STRUCTURED[key], original) is None:
            raise ValueError('structured_reference_number_requires_review')
        return original, 'structured_identifier_unchanged'
    if original == 'B/N':
        # User-supplied Avilda IE513 export preserves N730 B/N literally.
        if key == ('transport', 'N730'):
            return original, 'verified_Avilda_N730_numberless_literal'
        raise ValueError('numberless_imdas_projection_requires_review')
    if len(original) > MAX_REFERENCE_LENGTH:
        if key not in FREEFORM:
            raise ValueError('submission_zero_mapping_requires_policy_review')
        return '0', 'overlong_original_as_zero'
    return original, 'original_number'


def _projection(plan):
    bases = [_base(ref) for ref in plan.references]
    numbers = [number for number, _ in bases]
    reasons = [reason for _, reason in bases]
    groups = defaultdict(list)
    for index, ref in enumerate(plan.references):
        groups[(ref.code, numbers[index])].append(index)
    reserved = set(groups)
    for (code, original), indices in sorted(groups.items(), key=lambda item: (item[0][0] or '', item[0][1])):
        if len(indices) == 1:
            continue
        identities = {}
        for index in indices:
            ref = plan.references[index]
            identity = tuple(sorted((f.document_id, tuple(f.pages)) for f in ref.files))
            if not identity:
                raise ValueError('duplicate_reference_source_required')
            if identity in identities:
                raise ValueError('duplicate_reference_same_source')
            identities[identity] = index
        if original == 'B/N':
            raise ValueError('numberless_duplicate_projection_requires_review')
        if original == '0':
            raise ValueError('submission_zero_reference_collision_requires_review')
        if any((plan.references[i].kind, code) in STRUCTURED for i in indices):
            raise ValueError('structured_reference_duplicate_requires_review')
        if any((plan.references[i].kind, code) not in FREEFORM for i in indices):
            raise ValueError('submission_number_suffix_requires_policy_review')
        suffix = 1
        for identity, index in sorted(identities.items()):
            while (code, f'{original}-{suffix}') in reserved:
                suffix += 1
            alias = f'{original}-{suffix}'
            if len(alias) > MAX_REFERENCE_LENGTH:
                raise ValueError('submission_number_suffix_exceeds_limit')
            numbers[index] = alias; reasons[index] = 'reviewed_ordinary_duplicate_suffix'
            reserved.add((code, alias));suffix += 1
    return numbers, reasons


def submission_numbers(plan):
    return _projection(plan)[0]


def numbering_map(plan):
    numbers, reasons = _projection(plan)
    return [{'reference_index': index, 'kind': ref.kind, 'code': ref.code,
             'original_number': ref.number, 'submission_number': number, 'projection_reason': reason,
             'files': [file.model_dump(mode='json') for file in ref.files]}
            for index, (ref, number, reason) in enumerate(zip(plan.references, numbers, reasons), 1)]


def submission_references(plan):
    return [ref.model_copy(update={'number': number})
            for ref, number in zip(plan.references, submission_numbers(plan))]
