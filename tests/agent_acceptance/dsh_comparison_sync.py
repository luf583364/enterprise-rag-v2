"""Synchronize only the reviewed task patch into the owned comparison snapshot."""
from hashlib import sha256
import json
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'tests/dsh_comparison_runtime'
FILES='''apps/api/app/domain/context/resolver.py
apps/api/app/application/query_routing/attachment_followup.py
apps/api/app/application/model_access/chat_model_sources.py
apps/api/app/application/delivery/bounded_agent_delivery.py
apps/api/app/application/orchestration/bounded_chat_agent.py
apps/api/app/api/chat.py
apps/api/app/infrastructure/persistence/sqlite_session_message_store.py
apps/api/app/domain/agent_run/attachment_analysis_draft.py
apps/api/app/domain/agent_run/attachment_document_proposal.py
apps/api/app/application/analysis/attachment_draft_strategy.py
apps/api/app/application/analysis/attachment_full_text_analysis.py
apps/api/app/application/analysis/attachment_semantic_analysis_strategy.py
apps/api/app/application/analysis/attachment_semantic_entailment_verifier.py
apps/api/app/application/conversation/chat_service.py
apps/api/app/application/orchestration/attachment_full_text_primary_runtime.py
apps/api/app/schemas/events.py
apps/api/app/schemas/sessions.py
apps/api/app/application/conversation/server_memory_service.py
packages/shared-types/src/chat.ts
packages/shared-types/src/events.ts
apps/web/src/types/events.ts
apps/web/src/types/sessions.ts
apps/web/src/utils/sseParser.ts
apps/web/src/utils/messageStructuredResult.ts
apps/web/src/api/chat.ts
apps/web/src/stores/chat.ts
apps/web/src/stores/dialogue.ts
apps/web/src/components/MessageBubble.vue'''.splitlines()
assert all((ROOT/name).is_file() for name in FILES)
records=[]
for name in FILES:
    source=ROOT/name;target=BASE/'ws'/name
    before=sha256(target.read_bytes()).hexdigest() if target.exists() else None
    target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
    after=sha256(target.read_bytes()).hexdigest()
    assert after==sha256(source.read_bytes()).hexdigest()
    records.append({'path':name,'before_sha256':before,'after_sha256':after})
output=ROOT/'docs/reports/agent-comprehensive-20261102/evidence/dsh-comparison-patched-source-manifest.json'
assert not output.exists(),'Keep the previous manifest; select a new batch evidence filename.'
output.write_text(json.dumps(records,indent=2),encoding='utf-8')
print('Synchronized',len(records),'task files')
