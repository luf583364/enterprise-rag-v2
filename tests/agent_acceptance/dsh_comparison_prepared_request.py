"""Send a previously prepared exact-scope employee request once."""
from contextlib import closing
import sys,json
from dsh_comparison_baseline import login,inspect_result
from dsh_comparison_query import query
from client import REPORT
name=sys.argv[1]
folder=REPORT/'evidence'
assert not (folder/(name+'.json')).exists()
prepared=json.loads((folder/(name+'-prepared.json')).read_text(encoding='utf8'))
if name.endswith('-1'):
    message=json.loads((folder/'dsh-comparison-integrated13-1.json').read_text(encoding='utf8'))['input']['message']
elif name.endswith('-missing-ui'):
    message=json.loads((folder/'dsh-comparison-integrated-missing.json').read_text(encoding='utf8'))['input']['message']
else:
    message=prepared['source']['prompt']
with closing(login()) as c:
    current=next(s for s in c.get('/api/sessions').json() if s['session_id']==prepared['session']['session_id'])
    wire=query(c,name,message,current,[prepared['attachment_ref']])
    inspect_result(c,name,wire,current)
print('Completed '+name)
