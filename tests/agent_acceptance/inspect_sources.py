"""Inspect only the already granted policy KB's original document inventory."""
import sqlite3
import sys
from pathlib import Path
from client import BASE, ROOT, save
sys.path.insert(0,str(ROOT/'apps/api'))
from app.infrastructure.storage.file_store import FileStore

with sqlite3.connect((BASE/'ws/data/app.db').as_uri()+'?mode=ro',uri=True) as connection:
    rows=connection.execute("select document_id,storage_ref,media_type from document_revisions where kb_id='policy-v2'").fetchall()
save('policy-original-inventory',[dict(zip(('document_id','storage_ref','media_type'),r)) for r in rows])
store=FileStore(ROOT/'data/raw_documents')
for doc,ref,media in rows:
    path=store._revision_blob_path('policy-v2',ref)
    print(doc,media,path,path.exists())
