"""Real HTTP + actual API process exit; checkpoint and file must be reused."""
from contextlib import closing
import hashlib
import json
import time
from uuid import uuid4
from client import BASE,login,session,save

with closing(login()) as c:
    s=session(c,'process-crash-check')
    payload={'message':'ACCEPTANCE_FAULT: Alice owns inventory. Make an Excel file.',
        'session_id':s['session_id'],'stream':True,'history':[],'client_correlation_id':str(uuid4()),
        'expected_session_revision':s['message_revision'],'network_contract_version':'network-policy.v1',
        'answer_method':'cloud','expected_network_binding_revision':s['network_binding']['revision'],
        'execution_progress_version':'execution-task-progress.v2'}
    try:
        r=c.post('/api/chat',json=payload)
        raise AssertionError('expected actual process interruption')
    except (AssertionError,KeyboardInterrupt):raise
    except Exception as exc:failure=type(exc).__name__
    marker=json.loads((BASE/'crash-window.json').read_text())
    assert marker['registered_files']==0
    path=BASE/'ws/data/bounded-chat-runs'/marker['run_id']/'extracted.xlsx'
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    save('crash-before',{'transport_failure':failure,'marker':marker,'sha256':digest})
    print('API process exited after the actual file write; waiting for isolated restart',flush=True)
    deadline=time.monotonic()+120
    while time.monotonic()<deadline:
        try:
            r=c.get('/api/chat/agent-runs/'+marker['run_id'])
            if r.status_code==200:break
        except Exception:pass
        time.sleep(1)
    else:raise AssertionError('restart not observed')
    assert r.json()['status']=='interrupted'
    r=c.post('/api/chat/agent-runs/'+marker['run_id']+'/resume')
    save('crash-resume-response',{'status':r.status_code,'body':r.json()});r.raise_for_status()
    for _ in range(120):
        state=c.get('/api/chat/agent-runs/'+marker['run_id']).json()
        if state['status'] in ('completed','failed','cancelled'):break
        time.sleep(.5)
    assert state['status']=='completed',state
    assert path.stat().st_mtime_ns==marker['mtime_ns']
    assert hashlib.sha256(path.read_bytes()).hexdigest()==digest
    download=c.get('/api/chat/agent-runs/'+marker['run_id']+'/files/extracted');download.raise_for_status()
    assert hashlib.sha256(download.content).hexdigest()==digest
    save('crash-after',{'state':state,'same_file_bytes':True,'same_file_mtime':True,'download_verified':True})
    print('Actual checkpoint resumed, same file reused and downloaded',flush=True)
