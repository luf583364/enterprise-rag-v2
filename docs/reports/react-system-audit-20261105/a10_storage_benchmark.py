"""Local synthetic storage cost measurement; no model, service, or business DB."""
import argparse
import json
from pathlib import Path
import tempfile
import time
from unittest.mock import patch

from app.application.bounded_agent_progress import publish_progress
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore
from app.schemas.chat import ChatRequest

ROOT = Path(__file__).resolve().parents[3]


class MeasuredStore(AgentRunStore):
    written_bytes = 0
    writes = 0

    def _write(self, state, *args, **kwargs):
        folder = self.path(state['run_id'])
        before = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in folder.glob('*') if p.is_file()}
        result = super()._write(state, *args, **kwargs)
        for p in folder.glob('*'):
            if not p.is_file():
                continue
            size, modified = p.stat().st_size, p.stat().st_mtime_ns
            old_size, old_modified = before.get(p.name, (0, 0))
            if modified != old_modified:
                self.written_bytes += max(0, size - old_size) if p.name == 'events.jsonl' else size
        self.writes += 1
        return result


def request(index, session):
    return ChatRequest(message='synthetic storage check', session_id=session,
                       client_correlation_id=f'call-{index}', expected_session_revision=0)


def measure():
    with tempfile.TemporaryDirectory(prefix='a10-bench-', dir=ROOT / 'tests') as temp:
        store = MeasuredStore(Path(temp) / 'runs')
        state, _ = store.bind('owner', request(0, 'long-task'), 300)
        run = state['run_id']
        started = time.perf_counter()
        for step in range(65):
            store.reserve_model(run)
            for kind, offset in [('analyze', 0), ('read', 1)]:
                publish_progress(store, run, 'storage-check', 'execution', operation={
                    'operation_id': f'op-{step * 2 + offset:016x}', 'kind': kind,
                    'status': 'completed', 'label': f'{kind} synthetic part {step + 1}'})
        publish_progress(store, run, 'storage-check', 'delivery', 'completed')
        elapsed = time.perf_counter() - started
        state = store.read(run)
        assert len(state['events']) == 131 and state['execution_progress']['omitted_operation_count'] == 2
        progress = dict(steps=65, event_count=len(state['events']), writes=store.writes,
                        written_bytes=store.written_bytes, elapsed_seconds=elapsed,
                        disk_bytes=sum(p.stat().st_size for p in store.path(run).glob('*') if p.is_file()))
        foreign = set()
        for index in range(26):
            actor, session = ('target', 'history') if index < 2 else (f'other-{index}', f'other-session-{index}')
            item, _ = store.bind(actor, request(index, session), 300)
            other = item['run_id']
            store.append(other, {'type': 'answer_delta', 'content': 'synthetic ' * 26215})
            store.update(other, status='completed')
            if index >= 2:
                foreign.add(store.path(other) / 'state.json')
        reads = []
        original = Path.read_text

        def read_text(path, *args, **kwargs):
            if path in foreign:
                reads.append(path.stat().st_size)
            return original(path, *args, **kwargs)

        started = time.perf_counter()
        with patch.object(Path, 'read_text', read_text):
            for _ in range(3):
                listed = store.list('target', 'history')
                assert len(listed) == 2 and all(s['actor_id'] == 'target' for s in listed)
        return dict(progress=progress, history=dict(foreign_runs=len(foreign), requested_runs=2,
            repetitions=3, elapsed_seconds=time.perf_counter() - started,
            foreign_state_reads=len(reads), foreign_state_bytes_read=sum(reads)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--label', choices=['before', 'after'], required=True)
    label = parser.parse_args().label
    path = Path(__file__).with_name('a10-storage-cost.json')
    saved = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    saved[label] = measure()
    path.write_text(json.dumps(saved, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(saved[label]))
