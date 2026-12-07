"""Deterministic slow/late tool proposals via actual isolated HTTP and storage."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import time
from uuid import uuid4
from openpyxl import load_workbook
from client import BASE,login,session,save


def payload(c,message):
    s=session(c,'lifecycle-fixture')
    return {'message':message,'session_id':s['session_id'],'stream':True,'history':[],
        'client_correlation_id':str(uuid4()),'expected_session_revision':s['message_revision'],
        'network_contract_version':'network-policy.v1','answer_method':'cloud',
        'expected_network_binding_revision':s['network_binding']['revision'],'execution_progress_version':'execution-task-progress.v2'}


with closing(login()) as c:
    (BASE/'late-started').unlink(missing_ok=True)
    body=payload(c,'ACCEPTANCE_FAULT_LATE: Alice owns inventory. Make Excel.')
    with c.stream('POST','/api/chat',json=body) as response:
        response.raise_for_status();run=response.headers['x-agent-run-id']
        for line in response.iter_lines():
            if '"type": "start"' in line:break
    for _ in range(60):
        if (BASE/'late-started').exists():break
        time.sleep(.1)
    else:raise AssertionError('late proposal did not start')
    with c.stream('POST','/api/chat',json=body) as duplicate:
        assert duplicate.headers['x-agent-run-id']==run
    response=c.post('/api/chat/agent-runs/'+run+'/cancel');response.raise_for_status()
    assert response.json()['status']=='cancelled'
    assert c.post('/api/chat/agent-runs/'+run+'/resume').status_code==409
    time.sleep(9)
    state=json.loads((BASE/'ws/data/bounded-chat-runs'/run/'state.json').read_text())
    assert state['status']=='cancelled' and not state['files'] and not state['tool_calls']
    assert not any(e['type']=='answer_delta' for e in state['events'])
    save('http-cancel-late',{'run_id':run,'duplicate_reused':True,'observer_disconnect_preserved_run':True,
        'cancel_confirmed':True,'resume_denied':True,'late_tools':0,'late_files':0,'late_answers':0,'fixture':True})


def parallel(owner):
    with closing(login()) as c:
        body=payload(c,f'ACCEPTANCE_FAULT: {owner} owns inventory. Make Excel.')
        response=c.post('/api/chat',json=body);response.raise_for_status()
        run=response.headers['x-agent-run-id']
        file=c.get('/api/chat/agent-runs/'+run+'/files/extracted');file.raise_for_status()
        book=load_workbook(BytesIO(file.content),read_only=True)
        assert list(book.worksheets[0].values)==[('Task','Owner'),('inventory',owner)]
        book.close()
        return {'owner':owner,'session':body['session_id'],'run_id':run,'download_matches':True}
with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(parallel,['Alice','Bob']))
assert results[0]['run_id']!=results[1]['run_id'] and results[0]['session']!=results[1]['session']
save('http-parallel',{'fixture':True,'results':results})
print('Disconnect, active duplicate, cancel, late result and two-session isolation passed')
