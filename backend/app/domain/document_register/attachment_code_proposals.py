"""Dated Lithuanian code-label matches, never legal selection or approval.

3CMP v179 / 4CMP v27 / 36LT_13I v439 fetched 2026-11-01; receipts in
.local/attachment-parts-20261101. Export veterinary C657 label rechecked
against 3CMP v180 on 2026-11-04; purpose must be confirmed export.
No declaration mutation, legal filing approval, or external calls.
"""
_MATCHES={'cmr':'N730','invoice':'N380','packing_list':'N271','quality_certificate':'N003'}


def propose_code(kind, *, current, confirmed, purpose=None):
    result={'code':None,'candidate_code':None,'state':'TODO','authority':'dated_LT_codelist_only',
        'review_date':'2026-11-01','applicability_confirmed':False,'can_apply':False,
        'reason':'document_type_code_unknown'}
    if current is not True or confirmed is not True:
        return {**result,'reason':'document_not_current_or_confirmed'}
    if kind in _MATCHES:
        return {**result,'code':_MATCHES[kind],'state':'code_label_match',
            'reason':'code_label_matches_confirmed_document_not_final_selection'}
    if kind=='veterinary_certificate':
        if purpose=='export':
            return {**result,'code':'C657','state':'code_label_match',
                'review_date':'2026-11-04',
                'reason':'export_veterinary_certificate_label_match_not_final_selection'}
        return {**result,'candidate_code':'C657','reason':'veterinary_export_transit_code_applicability_unknown'}
    if kind=='origin_certificate':
        return {**result,'reason':'origin_form_code_applicability_unknown'}
    return result


def supporting_document_date_policy():
    """Pinned v3.10 SupportingDocumentCT/GSCT and III p131/144.

    Absence of an issue date alone is not an XSD failure. A specific legal
    measure may still impose document-specific conditions; never invent dates.
    """
    return {'source':'iMDAS_3.10_SupportingDocument','issue_date_unconditionally_required':False,
        'validity_date_unconditionally_required':False,'validity_date_is_issue_date':False,
        'specific_measure_checked':False,'missing_issue_date_alone_blocks_XML':False}
