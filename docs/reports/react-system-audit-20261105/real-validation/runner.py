"""Opt-in segmented real Analysis validation; default performs no provider I/O.

Retrieval and user identity are explicit synthetic fixtures. The actual published
model release, encrypted credential store, ModelRequestRuntime, network admission,
HTTP destination checks, Strategy, Verifier and Delivery are production code.
This is not an online KB publication or an end-to-end Chat acceptance claim.
"""
from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / 'apps/api'))

from budget import Budget, DEADLINE, ValidationStopped, governed_transport_budget

HERE = ROOT / 'tests' / '.react-a6-real'
MATERIALS = (
    ('purchase', '采购说明.txt', '验收期限为到货后五天。资料缺失时暂停验收。'),
    ('shift', '排班说明.txt', '交接期限为换班前十分钟。记录缺失时暂停交接。'),
)
CASES = (
    ('fact', '期限是什么？直接回答，不要表格，不要生成文件。'),
    ('summary', '总结这份材料，只要三句话，不用提出建议。'),
    ('diagnosis', '诊断资料或记录缺失的风险，给出依据和建议。'),
    ('table', '请用表格列出要求，不要生成文件。'),
    ('report', '详细报告：保留范围、要求、处理建议三个章节和全部条件。'),
)


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def control_plane():
    """Copy only active publication metadata and its encrypted credential rows."""
    from sqlalchemy import create_engine, event, select
    from sqlalchemy.engine import make_url
    from app.application.model_access_runtime import ModelAccessRuntime
    from app.core.app_config import get_app_config
    from app.core.config import Settings
    from app.infrastructure.model_access_secrets import ModelAccessCipher
    from app.infrastructure.persistence.db import make_engine, make_session_factory, init_db
    from app.infrastructure.persistence.sqlite_model_access_store import ModelAccessScope, SQLiteModelAccessStore
    from app.infrastructure.persistence.tables import ModelAccessWorkspaceRow, ModelAccessReleaseRow, ModelAccessCredentialRow

    settings = Settings()
    source_url = make_url(settings.database_url)
    if source_url.drivername != 'sqlite' or not source_url.database:
        raise RuntimeError('EXISTING_SQLITE_PUBLICATION_REQUIRED')
    source_path = Path(source_url.database).resolve(strict=True)
    if not source_path.is_relative_to(ROOT.resolve()):
        raise RuntimeError('PUBLICATION_OUTSIDE_APPROVED_PROJECT')
    source = create_engine('sqlite://', creator=lambda: sqlite3.connect(
        source_path.as_uri() + '?mode=ro', uri=True, check_same_thread=False))
    @event.listens_for(source, 'connect')
    def readonly(connection, _):
        connection.execute('PRAGMA query_only=ON')
    source_sessions = make_session_factory(source)
    scope = ModelAccessScope(settings.canonical_organization_id,
        str(get_app_config().analytics.get('source_profile') or 'smoke'))
    cipher = ModelAccessCipher(settings.model_access_encryption_key.get_secret_value(),
                               settings.model_access_encryption_key_id)
    source_models = ModelAccessRuntime(SQLiteModelAccessStore(source_sessions, cipher), scope,
                                       settings.model_access_destinations)
    source_snapshot = source_models.freeze()
    approved = {}
    for purpose in ('answer', 'attachment_analysis'):
        connection, model, binding = source_snapshot.model_binding(purpose, 'cloud')
        source_models.destination(connection)
        approved[purpose] = {'model_id': model.model_id, 'model_entry_id': model.model_entry_id,
            'connection_id': connection.connection_id, 'context_tokens': model.capabilities.context_tokens,
            'published_output_tokens': model.capabilities.max_output_tokens,
            'binding_output_tokens': binding.max_output_tokens}
    HERE.mkdir(parents=True, exist_ok=True)
    private = HERE / 'control.db'
    existing = private.exists()
    engine = make_engine('sqlite:///' + private.as_posix())
    sessions = make_session_factory(engine)
    if not existing:
      init_db(engine)
      with source_sessions() as src, sessions.begin() as dst:
        workspace = src.get(ModelAccessWorkspaceRow, (scope.workspace_id, scope.data_profile_id))
        release = src.get(ModelAccessReleaseRow, source_snapshot.release.release_id)
        dst.add(ModelAccessWorkspaceRow(workspace_id=workspace.workspace_id,
            data_profile_id=workspace.data_profile_id, draft_revision=0, draft_payload=None,
            activation_revision=workspace.activation_revision, state_payload=workspace.state_payload))
        dst.add(ModelAccessReleaseRow(**{column.name: getattr(release, column.name)
                                       for column in ModelAccessReleaseRow.__table__.columns}))
        # Network availability verifies every retained purpose binding. Keep
        # their encrypted references together with this unchanged publication;
        # the actual HTTP gate still admits only default/verifier model IDs.
        refs = [ref for _, ref in source_snapshot.credential_refs]
        for item in src.scalars(select(ModelAccessCredentialRow).where(
                ModelAccessCredentialRow.credential_ref.in_(refs))):
            dst.add(ModelAccessCredentialRow(**{column.name: getattr(item, column.name)
                                               for column in ModelAccessCredentialRow.__table__.columns}))
    source.dispose()
    models = ModelAccessRuntime(SQLiteModelAccessStore(sessions, cipher), scope, settings.model_access_destinations)
    snapshot = models.freeze()
    if snapshot != source_snapshot:
        raise RuntimeError('PUBLICATION_CLONE_IDENTITY_MISMATCH')
    manifest = {'prepared_at': datetime.now(UTC).isoformat(), 'deadline': DEADLINE.isoformat(),
        'release_id': snapshot.release.release_id, 'activation_revision': snapshot.activation_revision,
        'approved_models': approved, 'source_database_opened_readonly': True,
        'copied_data': ['active model workspace state', 'active immutable model release',
                        'encrypted credential rows required by unchanged publication availability'],
        'corporate_documents_or_business_rows_copied': False,
        'source_sha256': {path:sha256((ROOT/path).read_bytes()).hexdigest() for path in (
            'apps/api/app/application/attachment_full_text_analysis.py',
            'apps/api/app/application/attachment_semantic_analysis_strategy.py',
            'apps/api/app/application/attachment_semantic_entailment_verifier.py',
            'apps/api/app/application/answer_view_projector_v1.py',
            'apps/api/app/infrastructure/llm/model_access_generator.py')},
        'provider_calls': 0, 'mode': 'segmented_real_analysis_controlled_evidence',
        'limitations': ['Synthetic in-process identity and Evidence fixtures; no real KB publication.',
                        'Does not validate live HTTP Chat, uploaded-file grant or business-query ingress.',
                        'No embeddings, reranking, web search or analytics summary egress.'],
        'materials': [{'id': key, 'file_name': name, 'sha256': sha256(text.encode()).hexdigest()}
                      for key, name, text in MATERIALS]}
    dump(HERE / 'preflight.json', manifest)
    return SimpleNamespace(models=models, sessions=sessions, engine=engine, manifest=manifest)


def model_runtime(h, task_id, query, material):
    """Normal private network session + turn admission, using the synthetic user input."""
    from app.application.effective_capability_service import AuthorizationContext
    from app.application.model_request_runtime import ModelCallSources, ModelRequestRuntime
    from app.application.network_policy_service import NetworkPolicyService
    from app.application.network_source_service import NetworkSourceService
    from app.domain.identity.models import StoredSession, UserStatus
    from app.domain.network_policy.contracts import NetworkPreferenceV1, SourceAuthorizationV1, SourceVersionRefV1, TurnAdmissionV1
    from app.domain.query_routing.query_envelope import RuntimeSnapshot
    from app.infrastructure.persistence.sqlite_network_policy_store import SQLiteNetworkPolicyStore, NetworkPolicyScope

    actor = AuthorizationContext(actor_id='react-a6-synthetic-actor', actor_username='synthetic-validator',
        user_status=UserStatus.ACTIVE, role_keys=('admin',),
        capability_keys=frozenset({'network.external_model.use'}), authorization_revision=1)
    login = StoredSession(session_id='react-a6-synthetic-login', user_id=actor.actor_id,
        created_at=datetime.now(UTC)-timedelta(minutes=1), expires_at=DEADLINE, revoked_at=None)
    snapshot = RuntimeSnapshot(release_id='react-a6-synthetic-release', configuration_version='synthetic-v1',
        capability_registry_version='synthetic-v1', standard_business_model_version='synthetic-v1',
        data_profile_version='react-a6-synthetic-profile', source_binding_version='two-synthetic-inputs-v1')
    store = SQLiteNetworkPolicyStore(h.sessions)
    network = NetworkPolicyService(store, h.models, current_actor=lambda _: actor,
        current_auth_session=lambda key: login if key == login.session_id else None,
        source_authorizations=lambda _: facts, original_purpose_authorized=lambda _call, _actor: True,
        required_purposes=('answer', 'attachment_analysis'), network_modes_enabled=lambda: True,
        model_access_enabled=lambda: True)
    availability = network.availability(actor, login.session_id, snapshot)
    session, binding = network.create_session(NetworkPreferenceV1(contract_version='network-policy.v1',
        answer_method='cloud', expected_availability_revision=availability.availability_revision),
        actor, login.session_id, snapshot, session_type='qa', title='Synthetic validation',
        request_id=task_id, trace_id=task_id)
    context = network.resolve_context(actor, login.session_id, snapshot, session_id=session.session_id,
        request_id=task_id, trace_id=task_id, contract_version='network-policy.v1',
        answer_method='cloud', expected_binding_revision=binding.revision)
    source = SourceVersionRefV1(kind='conversation_turn', source_id=task_id, version='v1',
        content_hash=sha256((query+'\n'+material).encode()).hexdigest())
    store.record_turn_admission(NetworkPolicyScope(h.models.scope.workspace_id, snapshot.data_profile_version),
        TurnAdmissionV1(source=source, request_id=task_id, session_id=session.session_id,
            network_binding_revision=binding.revision, recipient_set_hash=binding.recipient_set_hash,
            purposes=('answer', 'attachment_analysis')), actor_id=actor.actor_id,
        request_id=task_id, trace_id=task_id)
    facts = (SourceAuthorizationV1(source=source, in_request_scope=True,
                                  currently_readable=True, lineage_resolved=True),)
    accepted = ModelCallSources(input_sources=(source,), conversation_sources=facts)
    sources = NetworkSourceService(store, None, None, current_actor=lambda _: actor,
        readable_kb_ids=lambda _: (), document_readable=lambda *_: False,
        original_scope_contains=lambda _call, ref, _kb: ref == source,
        current_destination_bindings=lambda: h.models.freeze().policy_bindings('cloud'))
    return ModelRequestRuntime(context, h.models, network, sources, lambda *_: accepted,
                               task_deadline=DEADLINE)


def analysis_request(query, name, text):
    """Reuse production Evidence normalization/admission around the exact tiny fixture."""
    from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
    from app.tests.test_attachment_execution_evidence_contract import _payload
    from app.tests.test_attachment_full_text_analysis import _request
    payload = _payload()
    excerpt = payload.excerpts[0].model_copy(update={'file_name': name, 'text': text,
        'content_hash': sha256(text.encode()).hexdigest(), 'char_start': 0, 'char_end': len(text)})
    request = _request(payload=payload.model_copy(update={'excerpts': (excerpt,)}))
    directive = request.directive.model_copy(update={'resolved_query': query})
    return AnalysisHandoffRequestV2.create(**{**request.model_dump(mode='python'), 'directive': directive,
        'directive_decision': request.directive_decision.model_copy(update={'directive_ref': directive.to_ref()}),
        'budget': request.budget.model_copy(update={'max_duration_ms': 180000, 'max_output_tokens':4096})})


class Completion:
    """The existing completion-port shape over a governed published purpose."""
    provider_id = 'published-managed'
    provider_version = 'retained-publication'
    def __init__(self, runtime, purpose):
        self.runtime, self.purpose = runtime, purpose
    def complete(self, request):
        return self.runtime.resolve(self.purpose, None).complete(request)
    def verification_limits(self):
        return self.runtime.resolve(self.purpose, None).verification_limits()


def execute(h, selected):
    from app.application.attachment_full_text_analysis import AttachmentFullTextAnalysisCoordinator
    from app.application.attachment_full_text_delivery import AttachmentFullTextDeliveryCoordinator
    from app.application.attachment_semantic_analysis_strategy import AttachmentSemanticAnalysisStrategy
    from app.application.attachment_semantic_entailment_verifier import AttachmentSemanticEntailmentVerifier
    from app.application.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1, attachment_compatibility_text
    from app.application.claim_verifier_v2 import ClaimVerifierV2
    budget = Budget(HERE / 'budget.json')
    allowed = {item['model_id'] for item in h.manifest['approved_models'].values()}
    results = json.loads((HERE/'summary.json').read_text(encoding='utf-8')) if (HERE/'summary.json').exists() else []
    with governed_transport_budget(budget, allowed_models=allowed):
        for key, name, material in MATERIALS:
            for shape, query in CASES:
                task_id = key+'-'+shape
                if selected and task_id not in selected:
                    continue
                try:
                    with budget.task(task_id):
                        runtime = model_runtime(h,task_id,query,material)
                        request = analysis_request(query,name,material)
                        coordinator = AttachmentFullTextAnalysisCoordinator(
                            strategy=AttachmentSemanticAnalysisStrategy(Completion(runtime,'answer'), document_template_enabled=True),
                            verifier=ClaimVerifierV2(semantic_verifier=AttachmentSemanticEntailmentVerifier(
                                Completion(runtime,'attachment_analysis'), max_input_tokens=None,
                                max_output_tokens=4096, max_duration_ms=None, repair_protocol=True)))
                        # The governed Evidence fixture uses its fixed logical
                        # clock; real egress authorization uses the wall clock.
                        logical_now = request.handoff_at + timedelta(seconds=1)
                        analysis = coordinator.analyze(request,produced_at=logical_now)
                        item = {'task':task_id,'query':query,'analysis_status':analysis.outcome,
                                'reason_codes':list(analysis.reason_codes),'text':None,'view':None,
                                'analysis_output':analysis.analysis_output.model_dump(mode='json')
                                if analysis.analysis_output is not None else None}
                        if analysis.artifact is not None:
                            delivery = AttachmentFullTextDeliveryCoordinator(projector=DeterministicAnswerViewProjectorV1(
                                attachment_document_template_enabled=True)).deliver(request.evidence,analysis.artifact,
                                locale='zh-CN',timezone='Asia/Shanghai',observed_at=logical_now+timedelta(seconds=1))
                            if delivery.answer_view is not None:
                                item.update(text=attachment_compatibility_text(delivery.answer_view),
                                    view=delivery.answer_view.model_dump(mode='json'))
                        results.append(item)
                        dump(HERE/(task_id+'.json'),item)
                except ValidationStopped:
                    dump(HERE/'summary.json',results)
                    raise
                except Exception as error:
                    # Failure of one independent case does not block the others.
                    item={'task':task_id,'error_type':type(error).__name__}
                    results.append(item)
                    dump(HERE/(task_id+'.json'),item)
                dump(HERE/'summary.json',results)
    return results


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute',action='store_true',help='Requires a current parent GO; performs real provider requests.')
    parser.add_argument('--case',action='append',default=[])
    args=parser.parse_args()
    if datetime.now(UTC) >= DEADLINE:
        print('HISTORICAL_AUTHORIZATION_WINDOW_CLOSED: no private control assets created; provider_calls=0')
        raise SystemExit(2 if args.execute else 0)
    from unittest.mock import patch
    from contextlib import ExitStack
    from app.infrastructure.governed_http import GovernedHttpClient
    with ExitStack() as patches:
        if not args.execute:
            for method in ('request_json','stream_json'):
                patches.enter_context(patch.object(GovernedHttpClient,method,
                    side_effect=AssertionError('DEFAULT_PREFLIGHT_PROVIDER_IO_FORBIDDEN')))
        h=control_plane()
        try:
          if args.execute:
            execute(h,set(args.case))
          else:
            # Import and fully build local contracts and network contexts without
            # resolving credentials or calling any HTTP/provider transport.
            for key,name,text in MATERIALS:
                analysis_request(CASES[0][1],name,text)
                model_runtime(h,'dry-'+key+'-'+uuid4().hex[:8],CASES[0][1],text)
            print('PREPARED: isolated control plane and synthetic contracts; provider_calls=0')
        finally:
            h.engine.dispose()
