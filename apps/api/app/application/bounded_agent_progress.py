"""Execution journal projection; labels describe actions, never verified findings."""
from datetime import UTC, datetime
import time

from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2
from app.schemas.events import TaskProgressEvent


def publish_progress(store, run_id, request_id, phase, status='running', operation=None):
    def update(state):
        now = time.time()
        prior = state.get('execution_progress', {})
        if (prior.get('status') in {'completed','limited','failed','cancelled','refused'}
                and (status in {'running',prior['status']} or prior['status']=='cancelled')
                and state.get('progress_attempt')==state.get('attempt',0)):
            return
        operations = [dict(item) for item in prior.get('operations', [])]
        if operation is not None:
            existing = next((item for item in operations if item['operation_id'] == operation['operation_id']), None)
            if existing is None:
                operations.append(operation | {'ordinal': len(operations) + 1})
            else:
                existing.update(operation)
        if status in {'completed', 'limited', 'failed', 'cancelled', 'refused'}:
            for item in operations:
                if item['status'] == 'running':
                    item.update(status='cancelled' if status == 'cancelled' else 'failed',
                                finished_at=datetime.fromtimestamp(now, UTC).isoformat())
                    item['elapsed_ms'] = max(0, int((now - datetime.fromisoformat(item['started_at']).timestamp()) * 1000))
        progress = ExecutionTaskProgressV2(
            request_id=request_id, agent_run_id=run_id,
            sequence=len(state['events']) + 1, plan_revision=0, phase=phase, status=status,
            started_at=datetime.fromtimestamp(state['created_at'], UTC),
            elapsed_ms=max(0, int((now - state['created_at']) * 1000)), operations=operations,
        )
        state['execution_progress'] = progress.model_dump(mode='json')
        state['progress_attempt']=state.get('attempt',0)
        state['events'].append(TaskProgressEvent(progress=progress).model_dump(mode='json'))
    state = store.change(run_id, update)
    return TaskProgressEvent(progress=ExecutionTaskProgressV2.model_validate(state['execution_progress']))
