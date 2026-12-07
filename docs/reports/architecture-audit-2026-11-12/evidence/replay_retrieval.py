"""Three frozen queries: actual planner/store, read-only DB, no API/Container/model."""
from __future__ import annotations
import ast
import datetime
import hashlib
import io
import json
from pathlib import Path
import re
import socket
import sqlite3
import sys
import time
import unicodedata
import zipfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent
PRIVATE = ROOT / '.tmp/verification/architecture-audit-20261112/replay-01'
sys.path.insert(0, str(ROOT / 'apps/api'))


def denied(*args, **kwargs):
    raise AssertionError('Network is forbidden in this read-only diagnostic')


socket.create_connection = denied
socket.socket.connect = denied
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from app.domain.knowledge_base.documents import ContentVersionManifestItem
from app.domain.knowledge_base.snapshots import KnowledgeBaseSnapshotRef
from app.domain.retrieval.planner import RetrievalPlanner, RetrievalIndexBinding
from app.domain.retrieval.request_context import RetrievalRequestContext, normalize_retrieval_query
from app.domain.retrieval.identifiers import extract_identifiers
from app.domain.retrieval.lexical import lexical_overlap_score, lexical_query_text
from app.infrastructure.vector.sqlite_store import SqliteVectorStore
from app.application.ingestion.index_rebuild_service import FileSystemKnowledgeBaseCandidateIndexArtifactStore
from app.infrastructure.storage.file_store import FileStore


def source_functions():
    # Load only the pure function bodies; do not import API or initialize its providers.
    path = ROOT / 'apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py'
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    wanted = {'best_preview_passage', 'direct_preview_span', '_row_identifier_rank',
              'rank_preview_candidates', '_preview_text_key', 'preview_display_indices'}
    constants = {'_PASSAGE_CHARS', '_SENTENCES', '_DIRECT_SUBJECT_BODY', '_LINE_LABEL',
                 '_MAX_HITS_PER_FILE', '_TABLE_ROW_QUERY'}
    body = [ast.ImportFrom(module='__future__',names=[ast.alias(name='annotations')],level=0)]
    for n in tree.body:
        if isinstance(n,ast.FunctionDef) and n.name in wanted:
            body.append(n)
        elif isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in constants for t in n.targets):
            body.append(n)
    assert len([n for n in body if isinstance(n,ast.FunctionDef)]) == len(wanted)
    scope = dict(re=re,unicodedata=unicodedata,extract_identifiers=extract_identifiers,
                 lexical_query_text=lexical_query_text,lexical_overlap_score=lexical_overlap_score)
    exec(compile(ast.fix_missing_locations(ast.Module(body=body,type_ignores=[])),str(path),'exec'),scope)
    return scope


def main():
    assert not PRIVATE.exists(), 'Preserve earlier diagnostic outputs; select a new run directory'
    PRIVATE.mkdir(parents=True)
    db = ROOT / 'data/app.db'
    uri = db.as_uri()+'?mode=ro'
    conn=sqlite3.connect(uri,uri=True); conn.row_factory=sqlite3.Row
    conn.execute('pragma query_only=on'); conn.execute('begin')
    release=dict(conn.execute("select r.*,k.row_version from knowledge_base_releases r join knowledge_bases k on k.kb_id=r.kb_id and k.active_release_id=r.release_id where r.kb_id='pdf'").fetchone())
    ref=KnowledgeBaseSnapshotRef.model_validate({**{k:release[k] for k in KnowledgeBaseSnapshotRef.model_fields if k in release and k!='schema_version'},'captured_row_version':release['row_version'],'release_manifest_hash':release['manifest_hash']})
    manifest=tuple(ContentVersionManifestItem.model_validate(dict(r)) for r in conn.execute('select document_id,revision_id,revision_number,content_hash,display_name,enabled from knowledge_base_content_manifest_items where kb_id=? and content_version_id=? and enabled=1',('pdf',release['content_version_id'])))
    engine=create_engine('sqlite:///'+uri+'&uri=true')
    @event.listens_for(engine,'connect')
    def readonly(c, _): c.execute('pragma query_only=on')
    store=SqliteVectorStore(sessionmaker(engine))
    artifacts=FileSystemKnowledgeBaseCandidateIndexArtifactStore(ROOT/'data/knowledge_base_candidate_indexes',vector_store=store)
    inspection,collection=artifacts.resolve_document_index_artifact('pdf',ref.document_index_version_id)
    _,facts=artifacts.resolve_table_fact_index_artifact('pdf',ref.table_fact_index_version_id)
    planner=RetrievalPlanner(None,store,collection=collection,identifier_hybrid_enabled=True,require_pinned_artifacts=True)
    functions=source_functions(); cases=[]; private=[]
    for sid,query in [('S01','介绍一下东华能源？'),('S02','介绍一下东华能源股份有限公司。'),('S03','介绍一下东华能源（茂名）碳纤维有限公司。')]:
        started=time.monotonic()
        pack=planner.plan(query,'pdf',top_k=20,index_binding=RetrievalIndexBinding(collection,ref.document_index_version_id),document_chunk_ids=tuple(sorted(inspection.chunk_ids)),snapshot_ref=ref,table_facts=facts,content_version_manifest=manifest,request_context=RetrievalRequestContext(normalize_retrieval_query(query),diversify_identifier_sources=True))
        ranked,subject=functions['rank_preview_candidates'](query,pack.items)
        indices=functions['preview_display_indices'](ranked,max_hits=8)
        def identity(item): return item.knowledge_base_lineage.chunk_id or item.knowledge_base_lineage.table_fact_id
        def detail(item):
            span=functions['direct_preview_span'](item.text,subject) if subject else None
            return dict(chunk_id=identity(item),file_id=item.file_id,source_span=item.source_span,score=item.score,
                        parent_bio=('1996' in item.text and '002221' in item.text),
                        parent_business=('公司自成立以来' in item.text),direct_span=span,
                        text_sha256=hashlib.sha256(item.text.encode()).hexdigest())
        visible=[ranked[i] for i in indices]
        cases.append(dict(id=sid,query=query,candidate_k=20,subject=subject,seconds=round(time.monotonic()-started,4),
                          initial_candidates=[detail(i) for i in pack.items],ranked=[detail(i) for i in ranked],
                          shown=[detail(i) for i in visible],no_embedding_calls=pack.embedding_call_count==0))
        private.append(dict(id=sid,shown=[dict(**detail(i),text=i.text) for i in visible]))
    blobs=FileStore(ROOT/'data/raw_documents'); originals=[]
    target_ids={r['file_id'] for case in cases for r in case['initial_candidates'] if r['parent_bio'] or r['parent_business']}
    for m in manifest:
        if m.document_id not in target_ids: continue
        rev=dict(conn.execute('select storage_ref,media_type from document_revisions where kb_id=? and revision_id=?',('pdf',m.revision_id)).fetchone())
        data=blobs.read_revision_blob('pdf',rev['storage_ref'],expected_content_hash=m.content_hash)
        text=''; parser='not extracted'
        if rev['media_type'].endswith('wordprocessingml.document'):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                tree=ET.fromstring(z.read('word/document.xml')); text=''.join(tree.itertext());parser='stdlib zip/xml'
        elif rev['media_type']=='application/pdf':
            import fitz
            with fitz.open(stream=data,filetype='pdf') as doc: text=''.join(page.get_text() for page in doc)
            parser='PyMuPDF text extraction'
        originals.append(dict(document_id=m.document_id,revision_id=m.revision_id,sha256=hashlib.sha256(data).hexdigest(),matches_manifest=hashlib.sha256(data).hexdigest()==m.content_hash,parser=parser,parent_bio=('1996' in text and '002221' in text),parent_business='公司自成立以来' in ''.join(text.split())))
    paths=['apps/api/app/domain/retrieval/planner.py','apps/api/app/domain/retrieval/lexical.py','apps/api/app/infrastructure/vector/sqlite_store.py','apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py','apps/api/app/application/ingestion/index_rebuild_service.py']
    result=dict(baseline_id='audit-20261112-b01',at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                method='actual planner and SQLite store; pure preview functions AST-selected; read-only published artifacts',
                limits=['No API/session authorization/Container exercised','Fixed candidate_k=20 diagnostic input, not proof of live configuration','No vector/model request or live DOM check','No production state mutations; private source text retained only locally'],
                source_hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths},
                release_id=ref.release_id,document_index_version_id=ref.document_index_version_id,artifact_hash=inspection.artifact_hash,
                chunk_count=len(inspection.chunk_ids),originals=originals,cases=cases)
    (PRIVATE/'passages.json').write_text(json.dumps(private,ensure_ascii=False,indent=2),encoding='utf8')
    (OUT/'retrieval-readonly-replay.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(dict(release=result['release_id'],chunks=result['chunk_count'],originals=originals,
                         cases=[dict(id=c['id'],candidates=len(c['initial_candidates']),shown=len(c['shown']),first=c['shown'][0],subject=c['subject']) for c in cases]),ensure_ascii=False))
    conn.close(); engine.dispose()


if __name__=='__main__': main()
