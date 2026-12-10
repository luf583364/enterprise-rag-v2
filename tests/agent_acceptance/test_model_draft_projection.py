"""Draft backup/restore keeps model defaults without exposing stored credentials."""
from copy import deepcopy

import pytest

from dsh_comparison_verifier_binding34aux import draft_write


@pytest.mark.parametrize('effort', ['absent', None, 'none', 'low', 'high', 'max'])
def test_draft_roundtrip_preserves_reasoning_default_and_legacy_absence(effort):
    model = {
        'model_entry_id': 'model', 'connection_id': 'connection', 'model_id': 'deepseek-flash',
        'display_name': 'Synthetic', 'model_kind': 'chat', 'capabilities': {},
        'metadata_provenance': {'source': 'admin_confirmed', 'confirmed_by': 'server-only'},
    }
    if effort != 'absent':
        model['reasoning_effort'] = effort
    snapshot = {
        'connections': [{'connection_id': 'connection', 'provider_key': 'deepseek',
                         'credential_ref': 'server-only-reference'}],
        'models': [model], 'purpose_bindings': [], 'search_service': None,
    }
    original = deepcopy(snapshot)
    projected = draft_write(snapshot, 7)
    written = projected['connections'][0]['models'][0]
    assert ('reasoning_effort' in written) == (effort != 'absent')
    if effort != 'absent':
        assert written['reasoning_effort'] == effort
    assert projected['connections'][0]['credential'] == {'action': 'retain'}
    assert 'credential_ref' not in projected['connections'][0]
    assert written['metadata_provenance'] == {'source': 'admin_confirmed'}
    assert snapshot == original and projected['expected_revision'] == 7
