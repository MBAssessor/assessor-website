"""Bounded diagnostics for actual IE515 Attachment bytes, not a local ZIP.

Retained iMDAS III v3.10 p443 R688LT/R689LT. The source says '3MB'
without a byte convention; the interval between decimal MB and MiB stays
unresolved. A magic signature is never proof of full MIME/content alignment
or of the dated 89LT classifier. No content is returned or transmitted.
"""
import base64
import binascii
import hashlib
import re

MAX_ATTACHMENTS = 9
MAX_ENCODED_CHARS = 4_000_000
DECIMAL_LIMIT = 3_000_000
BINARY_LIMIT = 3 * 1024 * 1024
_MAGIC = ((b'%PDF-', 'application/pdf'),
          (b'\x89PNG\r\n\x1a\n', 'image/png'), (b'\xff\xd8\xff', 'image/jpeg'))


def size_assessment(size):
    if type(size) is not int or size < 0:
        raise ValueError('invalid_attachment_size')
    if size > BINARY_LIMIT:
        return 'failed', 'attachment_exceeds_both_3mb_interpretations'
    if size > DECIMAL_LIMIT:
        return 'pending', 'attachment_3mb_byte_convention_required'
    return 'within_both_interpretations', None


def inspect_message_attachments(document):
    """Called only on the bounded, securely parsed, XSD-valid full message.

    Paths are unqualified direct IE515 children as in the pinned schema.
    No XML parsing, filesystem, database, network, or mutation occurs here.
    """
    result = {'contract_version': '1', 'scope': 'actual_ie515_attachment_content',
              'rules': ['R688LT', 'R689LT'], 'source_version': '3.10',
              'source_page': 443, 'state': 'unavailable', 'items': [],
              'blockers': [], 'business_rules_checked': False,
              'ready_for_submission': False, 'handoff_available': False,
              'local_package_assessed': False, 'mime_classifier_checked': False}
    if document.tag != '{http://lrmuitine.lt/mdas/IE515.xsd}IE515':
        result['blockers'] = ['ie515_attachment_context_invalid']
        return result
    attachments = document.findall('Attachment')
    if len(attachments) > MAX_ATTACHMENTS:
        result['blockers'] = ['ie515_attachment_count_exceeded']
        return result
    if not attachments:
        result['state'] = 'not_applicable_no_embedded_attachments'
        return result
    total = 0
    for index, attachment in enumerate(attachments, 1):
        path = f'/IE515[1]/Attachment[{index}]'
        item = {'path': path, 'content_sha256': None, 'decoded_size_bytes': None,
                'size_state': 'unavailable', 'mime_state': 'pending',
                'signature_hint': None, 'blockers': []}
        content_nodes, mime_nodes = attachment.findall('content'), attachment.findall('mimeType')
        if (len(content_nodes) != 1 or len(mime_nodes) != 1
                or len(content_nodes[0]) or len(mime_nodes[0])):
            item['blockers'].append('attachment_fields_invalid')
        else:
            raw = content_nodes[0].text or ''
            total += len(raw)
            if total > MAX_ENCODED_CHARS:
                item['blockers'].append('attachment_content_inspection_limit')
            else:
                try:
                    # XML Schema base64Binary permits only XML whitespace.
                    compact = re.sub(r'[ \t\r\n]', '', raw)
                    data = base64.b64decode(compact, validate=True)
                    # Reject noncanonical padding bits, which some decoders ignore.
                    if base64.b64encode(data).decode('ascii') != compact:
                        raise ValueError('noncanonical_base64')
                except (ValueError, binascii.Error):
                    item['blockers'].append('attachment_content_base64_invalid')
                else:
                    item['content_sha256'] = hashlib.sha256(data).hexdigest()
                    item['decoded_size_bytes'] = len(data)
                    item['size_state'], issue = size_assessment(len(data))
                    if issue:
                        item['blockers'].append(issue)
                    declared = (mime_nodes[0].text or '').strip().lower()
                    hint = next((mime for magic, mime in _MAGIC if data.startswith(magic)), None)
                    item['signature_hint'] = hint
                    if hint and declared != hint:
                        item['mime_state'] = 'failed_signature_conflict'
                        item['blockers'].append('attachment_mime_signature_conflict')
                    else:
                        item['blockers'].append('attachment_mime_content_validation_required')
                    if not data:
                        item['blockers'].append('attachment_content_empty')
        result['items'].append(item)
    result['blockers'] = sorted({code for item in result['items'] for code in item['blockers']})
    result['state'] = 'requires_review'
    return result
