"""Explicit test-only model and post-write process-death fixture."""
import json
import os
from pathlib import Path
import time


def install(base, mode):
    from app.infrastructure.llm.bounded_agent_model import BoundedAgentModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult
    from app.application.orchestration.bounded_agent_online import CURRENT_RUN
    original=BoundedAgentModel._generate
    marker=base/'crash-window.json'

    def generate(self,messages,*args,**kwargs):
        if not any('ACCEPTANCE_FAULT' in str(m.content) for m in messages):
            return original(self,messages,*args,**kwargs)
        self.before_call()
        self.record_call({'seconds':0,'usage':{'fixture':True}})
        if any('ACCEPTANCE_FAULT_LATE' in str(m.content) for m in messages):
            (base/'late-started').write_text('started')
            time.sleep(8)
        owner='Bob' if any('Bob owns' in str(m.content) for m in messages) else 'Alice'
        if messages[-1].type=='tool':message=AIMessage(content='Fixture complete')
        else:message=AIMessage(content='',tool_calls=[{'name':'write_extracted_excel','id':'fixture-write','args':{
            'table':{'sheet_name':'Items','columns':['Task','Owner'],'rows':[{'source_ref':'user-input',
                'quote':owner+' owns inventory.','values':['inventory',owner]}]}}}])
        return ChatResult(generations=[ChatGeneration(message=message)])
    BoundedAgentModel._generate=generate
    if mode!='crash':return
    replace=Path.replace
    def crash_after_replace(path,target):
        result=replace(path,target)
        target=Path(target)
        if target.name=='extracted.xlsx' and target.is_relative_to(base/'ws/data/bounded-chat-runs') and not marker.exists():
            state=json.loads((target.parent/'state.json').read_text(encoding='utf-8'))
            if state['payload']['message'].startswith('ACCEPTANCE_FAULT'):
                marker.write_text(json.dumps({'run_id':state['run_id'],'artifact':str(target),
                    'mtime_ns':target.stat().st_mtime_ns,'model_calls':state['model_calls'],'registered_files':len(state['files'])}),encoding='utf-8')
                os._exit(73)
        return result
    Path.replace=crash_after_replace
