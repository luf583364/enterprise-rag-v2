"""Real HTTP checks over already completed runs; no model or business re-execution."""
from contextlib import closing
import json
import httpx
from client import BASE,REPORT,URL,login,save

wire=json.loads((REPORT/'evidence/candidate03-sales.json').read_text(encoding='utf-8'))
verified=json.loads((REPORT/'evidence/candidate03-sales-verified.json').read_text())
run=verified['run_id'];endpoint='/api/chat/agent-runs/'+run
statepath=BASE/'ws/data/bounded-chat-runs'/run/'state.json'
before=json.loads(statepath.read_text(encoding='utf-8'))
checks={}
with closing(login()) as owner,closing(login(True)) as other:
    r=owner.post('/api/chat',json=wire['input']);r.raise_for_status()
    checks['completed_duplicate_same_run']=r.headers['x-agent-run-id']==run
    after=json.loads(statepath.read_text(encoding='utf-8'))
    checks['duplicate_no_new_model_or_tool']=before['model_calls']==after['model_calls'] and before['tool_calls']==after['tool_calls']
    checks['different_input_rejected']=owner.post('/api/chat',json=wire['input']|{'message':'different input'}).status_code==409
    checks['other_actor_run_hidden']=other.get(endpoint).status_code==404
    checks['other_actor_file_hidden']=other.get(before['files'][0]['url']).status_code==404
    checks['other_actor_session_denied']=other.get('/api/chat/agent-runs',params={'session_id':wire['input']['session_id']}).status_code in (403,404)
    checks['expired_resume_rejected']=owner.post(endpoint+'/resume').status_code==409
    replay=owner.get(endpoint+'/events',params={'after':len(before['events'])});replay.raise_for_status()
    checks['cursor_no_duplicate_events']=not replay.text.strip()
    checks['negative_cursor_rejected']=owner.get(endpoint+'/events',params={'after':-1}).status_code==422
with httpx.Client(base_url=URL,trust_env=False) as anonymous:
    checks['anonymous_run_denied']=anonymous.get(endpoint).status_code==401
    checks['anonymous_file_denied']=anonymous.get(before['files'][0]['url']).status_code==401
with closing(login()) as signedout:
    signedout.post('/api/auth/logout').raise_for_status()
    checks['logout_denied']=signedout.get(endpoint).status_code==401
save('http-security-idempotency',checks)
assert all(checks.values()),checks
print('Real HTTP ownership, logout, idempotency and event cursor checks passed')
