"""Local runner controls, real proxy/verifier, fake final bytes; no app/network."""
import json
import unittest
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from semantic_focus46_execute import (
    JsonOnlyDiagnosticTransport, load_suite, record_http_attempt, require_coverage_decision, validate_tasks,
)
from semantic_focus46_preflight import FIXTURES
from semantic_focus46_runner import DIAGNOSTIC_CALL, MeteredCompletion, run_case
from app.application.analysis.attachment_semantic_entailment_verifier import AttachmentSemanticEntailmentVerifier
from app.application.model_access.chat_model_sources import ChatModelSources
from app.application.model_access.model_evidence_scope import current_model_evidence, model_evidence_scope
from app.application.model_access.model_request_runtime import ModelRequestRuntime
from app.infrastructure.governed_http import GovernedHttpClient
from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy, published_model_scope
from app.tests.test_attachment_semantic_entailment_verifier import _claim


class RunnerControls(unittest.TestCase):
    def test_heldout_mode_checks_frozen_inputs_without_loading_expected_outcomes(self):
        read_bytes = Path.read_bytes

        def check_read(path):
            self.assertNotEqual(path.name, 'heldout48-expected.json')
            return read_bytes(path)

        with patch.object(Path, 'read_bytes', check_read):
            heldout, coverage, limit = load_suite(True)
        self.assertEqual({case['statement_kind'] for case in heldout.values()}, {'inference', 'recommendation'})
        self.assertEqual(len({case['document_sha256'] for case in heldout.values()}), 1)
        self.assertIsNone(coverage)
        self.assertEqual(limit, 4)
        manifest = json.loads((FIXTURES/'heldout48-manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(sha256((FIXTURES/'heldout48-expected.json').read_bytes()).hexdigest(), manifest['expected_sha256'])

        tasks = [{'case_id': key, 'kind': 'entailment'} for key in heldout]
        validate_tasks(tasks, set(heldout), {})
        for invalid in ([tasks[0],tasks[0]], [tasks[0],{**tasks[1],'kind':'coverage'}],
                        [tasks[0],{**tasks[1],'case_id':'S01_legal_paraphrase'}]):
            with self.assertRaises(ValueError):
                validate_tasks(invalid, set(heldout), {})
        fixed, original_coverage, original_limit = load_suite(False)
        self.assertEqual((len(fixed)+len(original_coverage['cases']), original_limit), (8,16))

    def test_heldout_mode_transport_stops_after_four_calls(self):
        class FakeClient(GovernedHttpClient):
            def _request_chunks(self, *_args, **_kwargs):
                yield b'{}'

        _, _, limit = load_suite(True)
        token = DIAGNOSTIC_CALL.set('verification_reduce')
        try:
            with JsonOnlyDiagnosticTransport(FakeClient,limit=limit) as transport:
                for _ in range(4):
                    self.assertEqual(FakeClient().request_json(None,'offline'), {})
                with self.assertRaisesRegex(RuntimeError,'ceiling'):
                    FakeClient().request_json(None,'offline')
                self.assertEqual(transport.calls, 4)
        finally:
            DIAGNOSTIC_CALL.reset(token)

    def test_heldout_runner_verifies_parsed_evidence_after_host_original_byte_check(self):
        heldout, _, _ = load_suite(True)
        case = heldout['H01_grounded_unknown']
        analysis, claim = _claim(text=case['candidate_content'], evidence_text=case['source_text'])
        evidence = analysis.evidence
        claim = claim.model_copy(update={'statement_kind': case['statement_kind']})
        self.assertNotEqual(evidence.items[0].candidate.content.source_content_hash, case['document_sha256'])
        runtime, sources = Mock(spec=ModelRequestRuntime), Mock(spec=ChatModelSources)
        runtime.context = sources.context = SimpleNamespace(
            request_id=evidence.request_ref.request_id, model_access_release_id='offline-release')
        runtime.embedding_cache = None
        runtime.trusted_sources = Mock(return_value=sources.for_model.return_value)
        operations = []

        class LocalModel:
            def verification_limits(self):
                return 8000, 2048, 10000

            def complete(self, request):
                operations.append(request.operation)
                payload = json.loads(request.prompt.split('VERIFICATION_DATA_START\n')[1].split('\nVERIFICATION_DATA_END')[0])
                quote = payload['evidence'][0]['quotes'][0]['id']
                return json.dumps({'units': [
                    {'id': unit['id'], 'verdict': 'supported', 'reason': 'justified_inference', 'evidence': [quote]}
                    for unit in payload['review_units']]})

        runtime.resolve.return_value = LocalModel()
        with TemporaryDirectory(dir=Path(__file__).resolve().parent) as output, patch('semantic_focus46_runner.datetime') as clock:
            clock.now.return_value = evidence.scope_grant_ref.expires_at - timedelta(seconds=5)
            result = run_case(case['case_id'], runtime=runtime, sources=sources, claim=claim,
                              evidence=evidence, output_directory=output, heldout=True)
        self.assertEqual(result.outcome, 'supported')
        self.assertEqual(operations, ['verification_reduce'])

    def test_coverage_technical_failure_stops_batch_but_missing_content_is_a_valid_decision(self):
        for failure in ('ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED',
                        'ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'):
            with self.assertRaisesRegex(RuntimeError, 'stop this batch'):
                require_coverage_decision(SimpleNamespace(failure_code=failure,items=()))
        require_coverage_decision(SimpleNamespace(failure_code=None,
            items=(SimpleNamespace(status='unfulfilled'),)))

    def test_real_proxy_verifier_repairs_once_and_all_other_transports_are_denied(self):
        analysis, claim = _claim(text='Alpha is approved.', evidence_text='Alpha is approved.')
        chunk_calls=[]
        observed=[]
        logs=[]

        class FakeClient(GovernedHttpClient):
            def _request_chunks(self, *args, **kwargs):
                kwargs['authorize']()  # Fake last boundary only; never opens sockets.
                chunk_calls.append(kwargs['payload'])
                yield json.dumps(kwargs['payload']).encode()

        client=FakeClient(request_id='offline-diagnostic')

        class LocalPublishedModel:
            def verification_limits(self): return (8000,2048,10000)
            def complete(self, request):
                self_check=current_model_evidence()
                if self_check is not analysis.evidence:raise AssertionError('Evidence scope missing')
                observed.append(request.operation)
                data=json.loads(request.prompt.split('VERIFICATION_DATA_START\n')[1].split('\nVERIFICATION_DATA_END')[0])
                raw='{' if len(observed)==1 else json.dumps({'outcome':'supported','units':[
                    {'id':unit['id'],'verdict':'supported','reason':'source_support','evidence':['Q1']}
                    for unit in data['review_units']]})
                return client.request_json(None,'unused-local',authorize=lambda:None,payload={'content':raw})['content']

        def resolve(purpose,evidence):
            self.assertEqual(purpose,'attachment_analysis')
            return LocalPublishedModel()

        with JsonOnlyDiagnosticTransport(FakeClient,limit=2) as transport:
            with self.assertRaises(RuntimeError):client.request_json(None,'unused-local')
            token=DIAGNOSTIC_CALL.set('verification_reduce')
            try:
                with self.assertRaises(RuntimeError):client.request_bytes(None,'unused-local')
                with self.assertRaises(RuntimeError):list(client.stream_json(None,'unused-local',protocol='sse'))
                with self.assertRaises(RuntimeError):list(client._request_chunks(None,'unused-local'))
            finally:DIAGNOSTIC_CALL.reset(token)
            completion=MeteredCompletion(PurposeModelProxy('attachment_analysis'),logs.append)
            with published_model_scope(resolve),model_evidence_scope(analysis.evidence):
                with self.assertRaises(RuntimeError):completion.complete(SimpleNamespace(operation='answer'))
                self.assertEqual(completion.calls,0)
                result=AttachmentSemanticEntailmentVerifier(completion,max_input_tokens=None,
                    max_output_tokens=None,max_duration_ms=None,repair_protocol=True).verify(claim,analysis.evidence)
                self.assertEqual(result.outcome,'supported')
                self.assertEqual(observed,['verification_reduce','verification_repair'])
                self.assertEqual(transport.calls,2)
                with self.assertRaises(RuntimeError):completion.complete(SimpleNamespace(operation='verification_repair'))
                # Even another metered task cannot exceed the global allowance.
                token=DIAGNOSTIC_CALL.set('verification_reduce')
                try:
                    with self.assertRaises(RuntimeError):client.request_json(None,'unused-local')
                finally:DIAGNOSTIC_CALL.reset(token)
            self.assertEqual(len(chunk_calls),2)
            self.assertFalse(DIAGNOSTIC_CALL.get())
        self.assertEqual([entry['operation'] for entry in logs if entry['status']=='call_started'],observed)

    def test_http_attempt_persists_before_handoff_and_cannot_repeat_in_run(self):
        tmp=Path(__file__).resolve().parent/'runner_local_checks'/uuid4().hex
        tmp.mkdir(parents=True)
        try:
            task={'case_id':'test_case','kind':'entailment','request':{'message':'fixed input'}}
            record_http_attempt(Path(tmp),task)
            marker=json.loads((Path(tmp)/'test_case-attempt.json').read_text())
            self.assertEqual(marker['status'],'http_attempt_started')
            self.assertNotIn('message',marker)
            with self.assertRaises(FileExistsError):record_http_attempt(Path(tmp),task)
        finally:
            (tmp/'test_case-attempt.json').unlink(missing_ok=True)
            tmp.rmdir()


if __name__=='__main__':unittest.main()
