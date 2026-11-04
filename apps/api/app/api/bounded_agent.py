"""Thin HTTP/composition adapter for existing controlled queries and owned files."""
import asyncio
from decimal import Decimal
from hashlib import sha256
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from app.api.auth import require_authenticated, get_identity_service
from app.application.container import get_container
from app.application.bounded_agent_online import (
    JOBS, SUBMIT_LOCK, artifact_file, execute, guard, response, sessions, store_for, view,
)
from app.core.config import get_settings
from app.core.app_config import get_app_config
from app.core.flags import require_flag
from app.schemas.chat import ChatRequest
from app.schemas.bounded_agent import BoundedAgentRunViewV1
from app.domain.context.session_store import SessionNotFound
from app.schemas.data_platform import SalesDataQueryRequestV1, LogisticsDataQueryRequestV1

router=APIRouter(prefix='/api/chat/agent-runs',tags=['chat-agent'],
                 dependencies=[Depends(require_flag('bounded_chat_agent_v1'))])


def knowledge_scope(settings,actor):
    if not actor.has_capability('knowledge.query.execute'):return {'kb_ids':[],'authorization_revision':actor.authorization_revision,'expires_at':None}
    from app.api.knowledge_bases import get_readable_knowledge_base_service
    catalog=get_readable_knowledge_base_service(settings).list_accessible(actor=actor)
    return {'kb_ids':[kb.kb_id for kb in catalog.knowledge_bases],
            'authorization_revision':catalog.authorization_revision,
            'expires_at':catalog.authorization_revalidate_at.timestamp() if catalog.authorization_revalidate_at else None}


def build_agent(active,request,principal,container,settings,sources):
    from app.application.bounded_chat_agent import BoundedChatAgent
    from app.api.data_platform import _query
    store,run_id=active;identities=get_identity_service(settings)

    def current():
        guard(store,run_id,principal,container,identities,lambda actor:knowledge_scope(settings,actor))
        actor=identities.authorization.resolve(principal)
        return [{'rule_id':r.rule_id,'display_name':r.display_name} for r in
                container.data_query_rule_service.list_rules(actor=actor) if r.can_execute]

    async def query(rule_id,start,end):
        current()
        actor=identities.authorization.resolve(principal)
        rule=container.data_query_rule_service.require_query(actor=actor,rule_id=rule_id)
        request_type=LogisticsDataQueryRequestV1 if rule.source_id.startswith('logistics_') else SalesDataQueryRequestV1
        payload=request_type(rule_id=rule_id,rule_version=rule.rule_version,definition_hash=rule.definition_hash,
                             period_start=start,period_end_exclusive=end,granularity='month')
        store.change(run_id,lambda s:s['rules'].update({rule_id:rule.definition_hash}))
        result=await _query(payload,actor,principal,container,identities)
        tables=[b for b in result.model_dump(mode='json')['answer_view']['blocks'] if b['kind']=='data_table']
        if len(tables)!=1 or not tables[0]['rows']:raise ValueError('AGENT_QUERY_TABLE_UNAVAILABLE')
        rows=[{c['column_id']:c['value'] for c in r['cells']} for r in tables[0]['rows']]
        columns=list(rows[0])
        # Preserve the verified view's values and order; never calculate business figures here.
        values=[[int(Decimal(r[c])) if c.endswith('_count') else r[c] for c in columns] for r in rows]
        return {'columns':columns,'rows':values,'request_id':result.request_id,
                'definition_hash':rule.definition_hash,'source_id':rule.source_id,
                'source_profile':get_app_config().analytics.get('source_profile','smoke'),
                'period_start':start,'period_end_exclusive':end}

    def read_sources():
        current()
        return container.office_skill_chat.materialize(identities.authorization.resolve(principal),request,
                                                       include_current_text=False)

    def read_manifest(ref):
        from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1
        from app.domain.agent_run.attachment_read import AttachmentReadSource
        current()
        if ref not in request.attachment_refs:raise PermissionError('AGENT_ATTACHMENT_OUT_OF_SCOPE')
        attachments=container.chat_attachment_store
        actor=identities.authorization.resolve(principal)
        record,raw=attachments.read_owned_analysis_manifest(ref,actor_id=actor.actor_id,session_id=request.session_id)
        _,original=attachments.read_owned_original(ref,actor_id=actor.actor_id,session_id=request.session_id)
        manifest=AttachmentAnalysisManifestV1.model_validate_json(raw)
        if (manifest.attachment_ref!=ref or sha256('\n'.join(s.text for s in manifest.segments).encode()).hexdigest()!=manifest.content_hash):
            raise ValueError('AGENT_ATTACHMENT_MANIFEST_CHANGED')
        return AttachmentReadSource(manifest,record.created_at,sha256(original).hexdigest())

    def read_generated_tables(ref):
        from openpyxl import load_workbook
        from app.application.bounded_agent_table_edit import build_generated_table_base
        from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1

        current()
        if ref not in request.attachment_refs:raise PermissionError('AGENT_ATTACHMENT_OUT_OF_SCOPE')
        manifest=sources.latest_generated_files
        if manifest is None:return ()
        if manifest.session_id!=request.session_id:raise PermissionError('AGENT_GENERATED_TABLE_SESSION_MISMATCH')
        previous=guard(store,manifest.run_id,principal,container,identities,lambda actor:knowledge_scope(settings,actor))
        if previous['session_id']!=request.session_id or previous['status']!='completed':
            raise PermissionError('AGENT_GENERATED_TABLE_UNAVAILABLE')
        if not previous.get('analysis_draft'):return ()  # Query/extracted files have no bound Analysis rows.
        draft=AttachmentAnalysisDraftV1.model_validate(previous['analysis_draft'])
        if not any(claim.record_set is not None and claim.source_refs==(ref,) for claim in draft.claims):
            return ()  # A legitimate read of another file has no applicable editing base.
        bases=[];pins=[]
        for item in manifest.files:
            artifact,path=artifact_file(store,previous,item.artifact_id,item.sha256)
            if artifact['filename']!=item.filename:raise ValueError('AGENT_GENERATED_TABLE_FILE_CHANGED')
            book=load_workbook(path,read_only=True,data_only=False)
            try:
                if not book.sheetnames:raise ValueError('AGENT_GENERATED_TABLE_CONTENT_CHANGED')
                sheet=book.worksheets[0]
                values=list(sheet.values)
                columns=artifact.get('columns');rows=artifact.get('rows')
                if (not columns or not rows or sheet.title in {'来源明细','交付说明'}
                        or values!=[tuple(columns),*map(tuple,rows)]):
                    raise ValueError('AGENT_GENERATED_TABLE_CONTENT_CHANGED')
                base=build_generated_table_base(
                    base_ref='generated-'+sha256(f'{manifest.run_id}\n{item.artifact_id}\n{item.sha256}'.encode()).hexdigest(),
                    sheet_name=sheet.title,columns=list(values[0]),rows=[list(row) for row in values[1:]],analysis_draft=draft)
            finally:book.close()
            if any(row.source_refs!=(ref,) for row in base.rows):
                return ()
            bases.append(base)
            pins.append({'run_id':manifest.run_id,'artifact_id':item.artifact_id,'sha256':item.sha256})
        def retain(state):
            existing=state.setdefault('base_files',[])
            for pin in pins:
                if pin not in existing:existing.append(pin)
            # The prior guard checked these exact bytes/version and each row was
            # bound to the delivered workbook. Reuse only its pinned evidence.
            prior_source=previous['sources'].get(ref, {})
            prior_chunks=prior_source.get('read_chunks', {})
            prior_locators=prior_source.get('read_locators', {})
            required={chunk for base in bases for row in base.rows for chunk in row.source_chunk_ids or ()}
            if required and required <= prior_chunks.keys() and required <= prior_locators.keys():
                selected={chunk:text for chunk,text in prior_chunks.items() if chunk in required}
                current_source=state['sources'].get(ref, {})
                if current_source and any(current_source.get(key)!=prior_source.get(key)
                        for key in ('content_sha256','source_version','manifest_hash')):
                    raise ValueError('AGENT_ATTACHMENT_MANIFEST_CHANGED')
                chunks={**selected,**current_source.get('read_chunks', {})}
                locators={**{chunk:prior_locators[chunk] for chunk in selected},**current_source.get('read_locators', {})}
                reused=[chunk for chunk in chunks if chunk in current_source.get('reused_chunk_ids', ())
                        or chunk not in current_source.get('read_chunks', {})]
                text='\n'.join(chunks.values())
                state['sources'][ref]={**prior_source,**current_source,'read_chunks':chunks,
                    'read_locators':locators,'reused_chunk_ids':reused,'text':text,'text_sha256':sha256(text.encode()).hexdigest()}
        if pins:store.change(run_id,retain)
        return tuple(bases)

    def pin_citations(items):
        allowed=store.read(run_id).get('knowledge_scope',{}).get('kb_ids',[])
        targets=[]
        for item in items:
            if not item.file_id or not allowed:continue
            matches=[kb for kb in allowed if container.knowledge_base_change_store.get_document(kb,item.file_id) is not None]
            if len(matches)!=1:raise PermissionError('agent_citation_scope_unavailable')
            targets.append({'kb_id':matches[0],'document_id':item.file_id})
        store.update(run_id,knowledge_documents=targets)

    return BoundedChatAgent(store=store,run_id=run_id,guard=current,query=query,
                            read_sources=read_sources,read_manifest=read_manifest,bind_sources=sources.bind_agent_attachment,
                            read_generated_tables=read_generated_tables,
                            pin_citations=pin_citations,
                            pin_knowledge=lambda:store.update(run_id,knowledge_scope=knowledge_scope(settings,identities.authorization.resolve(principal))))


def owned(run_id,principal):
    settings=get_settings();container=get_container();store=store_for(settings)
    authorize=lambda:guard(store,run_id,principal,container,get_identity_service(settings),lambda actor:knowledge_scope(settings,actor))
    return store,authorize,authorize()


@router.get('',response_model=list[BoundedAgentRunViewV1])
def list_runs(session_id:str,principal=Depends(require_authenticated)):
    container=get_container();settings=get_settings();store=store_for(settings)
    try:sessions(container,principal).current_revision(session_id)
    except SessionNotFound:raise HTTPException(404,'agent_session_not_found') from None
    return [view(guard(store,s['run_id'],principal,container,get_identity_service(settings),lambda actor:knowledge_scope(settings,actor)))
            for s in store.list(principal.user_id,session_id)]


@router.get('/{run_id}',response_model=BoundedAgentRunViewV1)
def get_run(run_id:str,principal=Depends(require_authenticated)):
    return view(owned(run_id,principal)[2])


@router.get('/{run_id}/events')
def events(run_id:str,after:int|None=None,principal=Depends(require_authenticated)):
    if after is not None and after<0:raise HTTPException(422)
    store,authorize,state=owned(run_id,principal)
    return response(store,run_id,authorize,state['attempt_start'] if after is None else after)


@router.post('/{run_id}/cancel',response_model=BoundedAgentRunViewV1)
async def cancel(run_id:str,principal=Depends(require_authenticated)):
    store,authorize,state=owned(run_id,principal)
    async with SUBMIT_LOCK:
        if state['status']=='completed':raise HTTPException(409,'agent_already_completed')
        store.update(run_id,status='cancelled',error='agent_cancelled')
        task=JOBS.get(run_id)
        if task is not None:
            task.cancel();await asyncio.gather(task,return_exceptions=True)
    return view(store.read(run_id))


@router.post('/{run_id}/resume',response_model=BoundedAgentRunViewV1)
async def resume(run_id:str,http_request:Request,principal=Depends(require_authenticated)):
    from app.api.chat import _chat
    store,authorize,state=owned(run_id,principal)
    container=get_container();settings=get_settings();service=sessions(container,principal)
    async with SUBMIT_LOCK:
        if state['status']=='cancelled' or (state['deadline'] is not None and time.time()>=state['deadline']):
            raise HTTPException(409,'agent_resume_unavailable')
        if state['status']=='completed' or run_id in JOBS:return view(state)
        if service.current_revision(state['session_id'])!=state['memory_revision']:
            raise HTTPException(409,'agent_stale_resume')
        payload={k:v for k,v in state['payload'].items() if k in state.get('payload_fields',state['payload'])}
        request=ChatRequest.model_validate(payload).model_copy(update={'expected_session_revision':state['memory_revision']})
        async def invoke():
            return await _chat(request,principal.role.value,container,settings,principal,http_request)
        JOBS[run_id]=asyncio.create_task(execute(store,run_id,invoke,authorize,service,True,
            lease_seconds=settings.session_memory_turn_lease_seconds))
    return view(store.read(run_id))


@router.get('/{run_id}/files/{artifact_id}')
def download(run_id:str,artifact_id:str,principal=Depends(require_authenticated)):
    store,authorize,state=owned(run_id,principal)
    artifact,path=artifact_file(store,state,artifact_id)
    return FileResponse(path,filename=artifact['filename'],media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
