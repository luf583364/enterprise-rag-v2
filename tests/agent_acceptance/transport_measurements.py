"""Content-free whole-request transport counts, including pre-agent model calls."""
import json
import time
from threading import Lock

def install(base):
    from app.application.orchestration.bounded_agent_online import CURRENT_RUN
    from app.infrastructure.governed_http import GovernedHttpClient
    lock=Lock()
    request=GovernedHttpClient.request_json
    stream=GovernedHttpClient.stream_json
    def record(active,client,payload,started,error):
        if active is None:return
        kind='tool_model' if payload.get('tools') else 'model' if 'messages' in payload else 'embedding' if 'input' in payload else 'other'
        row={'run_id':active[1],'request_id':client.request_id,'kind':kind,'started':started,
             'seconds':time.time()-started,'error':error}
        with lock,(base/'transport-measurements.jsonl').open('a',encoding='utf-8') as f:
            f.write(json.dumps(row)+'\n')
    def measured(self,*args,**kwargs):
        active=CURRENT_RUN.get();started=time.time();error=None
        try:return request(self,*args,**kwargs)
        except BaseException as exc:error=type(exc).__name__;raise
        finally:record(active,self,kwargs.get('payload') or {},started,error)
    def measured_stream(self,*args,**kwargs):
        active=CURRENT_RUN.get();started=time.time();error=None
        try:yield from stream(self,*args,**kwargs)
        except BaseException as exc:error=type(exc).__name__;raise
        finally:record(active,self,kwargs.get('payload') or {},started,error)
    GovernedHttpClient.request_json=measured
    GovernedHttpClient.stream_json=measured_stream
