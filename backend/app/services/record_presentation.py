"""Pure type-aware presentation compatibility, never schema/profile conversion.

Unknown dataset metadata is unrelated to the view and must be preserved by the
caller. Unknown node attributes/children or ambiguity block inference, not loss.
"""

def compatible_presentation_shape(schema, tree):
    count = 0
    allowed = {'tag', 'text', 'children', 'registry_snapshot', 'paper_data'}

    def walk(spec, node, depth):
        nonlocal count
        count += 1
        if count > 20000 or depth > 35 or not isinstance(node, dict):
            return False
        if set(node) - allowed or node.get('tag') != spec['tag']:
            return False
        value = node.get('text', '')
        children = node.get('children', [])
        if not isinstance(value, str) or len(value) > 20000 or not isinstance(children, list):
            return False
        if any(key in node and not isinstance(node[key], dict) for key in ('registry_snapshot', 'paper_data')):
            return False
        fields = spec.get('children', [])
        if not fields:
            return not children
        if value:
            return False
        candidates = {field['tag']: field for field in fields if not field.get('system')}
        seen = {}
        for child in children:
            if not isinstance(child, dict):
                return False
            tag = child.get('tag')
            if not isinstance(tag, str):
                return False
            field = candidates.get(tag)
            seen[tag] = seen.get(tag, 0) + 1
            if not field or seen[tag] > field['max'] or not walk(field, child, depth + 1):
                return False
        # Missing required values remain an incomplete draft, never PASS.
        return True

    return isinstance(schema, dict) and walk(schema, tree, 0)


def resolve_declaration_presentation(record_type, stored_id, tree, specs):
    if stored_id is not None:
        spec = next((spec for spec in specs if spec['id'] == stored_id), None)
        if not isinstance(stored_id, str) or not spec or spec.get('record_type') != record_type or spec.get('mode') != 'new_declaration':
            return {'status': 'unsupported'}
        return ({'status': 'resolved', 'id': spec['id'], 'source': 'stored'}
                if compatible_presentation_shape(spec['tree'], tree) else {'status': 'unsupported'})
    matches = [spec for spec in specs if spec.get('record_type') == record_type
               and spec.get('mode') == 'new_declaration'
               and compatible_presentation_shape(spec['tree'], tree)]
    if len(matches) == 1:
        return {'status': 'resolved', 'id': matches[0]['id'], 'source': 'compatible'}
    return {'status': 'ambiguous' if matches else 'unsupported'}


def saved_declaration_presentation(record_type, metadata, tree):
    """Resolve ONLY from the trusted record type and saved base dataset."""
    from app.services.customs_forms import profiles, profile
    stored_id = metadata.get('customs_form_id')
    candidates = [item for item in profiles() if item.get('record_type') == record_type
                  and item.get('mode') == 'new_declaration']
    if stored_id is not None:
        # A forged/unknown/wrong-type saved ID cannot fall back to inference.
        candidates = [item for item in candidates if item['id'] == stored_id]
    return resolve_declaration_presentation(record_type, stored_id, tree,
                                           [profile(item['id']) for item in candidates])
