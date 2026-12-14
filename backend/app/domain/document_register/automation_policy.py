"""Fixed controller permissions; untrusted evidence can never grant capabilities.

These permissions complement each adapter's opt-in, tenant, source and audit
checks. They authorize no human API action and expose no executable tools.
"""

AUTOMATIC = frozenset({
    'original_safety_ocr', 'document_proposal', 'attachment_proposal',
    'description_proposal', 'technical_copy_generation', 'discrepancy_draft',
    'em_status_read', 'ops_read',
})
HUMAN_REQUIRED = frozenset({
    'apply', 'organisation_confirmation', 'sign', 'customs_send', 'client_mail',
    'imdas_information_send', 'ncts_information_send',
    'client_information_request', 'client_documents_send',
})


def decision(operation):
    """Exact server-owned operation names only; unknown inputs fail closed."""
    if type(operation) is not str:
        return 'forbidden'
    if operation in AUTOMATIC:
        return 'automatic'
    if operation in HUMAN_REQUIRED:
        return 'human_required'
    return 'forbidden'


def automatic_allowed(operation):
    return decision(operation) == 'automatic'
