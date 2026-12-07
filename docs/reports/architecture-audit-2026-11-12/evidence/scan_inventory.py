"""Read source text only; never import the application's startup or providers."""
import ast
import collections
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent.parent
ROOTS = ['apps/api/app', 'apps/api/alembic', 'apps/api/config', 'apps/api/scripts',
         'apps/web/src', 'apps/web/e2e', 'apps/desktop/src', 'packages', 'scripts',
         'deploy', 'tests/evaluation', 'tests/agent_acceptance', '.agents/skills']
EXCLUDE = {'node_modules', '__pycache__', '.venv', 'venv', 'ws', 'dist', 'build'}
EXT = {'.py', '.ts', '.vue', '.js', '.mjs', '.cjs', '.yaml', '.yml', '.toml', '.json',
       '.md', '.txt', '.ps1', '.sh', '.css', '.html', '.sql'}


def stable(category, path, name):
    return category + '-' + hashlib.sha256(f'{path}:{name}'.encode()).hexdigest()[:12]


def expr(node):
    return ast.unparse(node) if node is not None else None


def scan():
    items, relations, errors, symbols = [], [], [], []
    files = sorted({p for root in ROOTS for p in (ROOT / root).rglob('*')
                    if p.is_file() and p.suffix in EXT and not EXCLUDE.intersection(p.parts)})
    files += [ROOT / x for x in ('package.json', 'package-lock.json', 'apps/api/pyproject.toml',
              'apps/web/package.json', 'apps/web/package-lock.json', 'apps/desktop/package.json',
              'apps/desktop/package-lock.json', '.env.example') if (ROOT / x).is_file()]
    modules = {}
    def add(cat, path, line, name, **extra):
        item = dict(id=stable(cat, path, name), category=cat, path=path, line=line, name=name,
                    usage_status='discovered_runtime_reachability_unconfirmed', chain='cross-cutting',
                    evidence_status='source_discovered', mapped=False,
                    unknown='Actual runtime reachability and downstream semantics require manual mapping')
        item.update(extra)
        items.append(item)
        return item
    for p in files:
        rel = p.relative_to(ROOT).as_posix()
        raw = p.read_bytes()
        f = add('file', rel, 1, rel, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
        if p.suffix != '.py':
            continue
        try:
            tree = ast.parse(raw.decode('utf-8-sig'), filename=rel)
        except (SyntaxError, UnicodeError) as ex:
            errors.append(dict(path=rel, error=str(ex))); continue
        module = rel.removeprefix('apps/api/').removesuffix('.py').replace('/', '.')
        modules[module] = rel
        def visit(body, parent=''):
            for n in body:
                if isinstance(n, ast.ClassDef):
                    visit(n.body, parent + n.name + '.')
                    for stmt in n.body:
                        if isinstance(stmt, ast.Assign) and any(isinstance(t, ast.Name) and t.id == '__tablename__' for t in stmt.targets):
                            add('data_object', rel, stmt.lineno, expr(stmt.value), symbol=n.name)
                    if 'config' in rel or 'settings' in rel:
                        for stmt in n.body:
                            if isinstance(stmt, ast.AnnAssign):
                                key = expr(stmt.target)
                                secret = any(s in key.lower() for s in ('password', 'secret', 'credential', 'token', 'api_key'))
                                add('configuration', rel, stmt.lineno, parent+n.name+'.'+key,
                                    annotation=expr(stmt.annotation), default='[omitted-sensitive]' if secret else expr(stmt.value),
                                    runtime_value='unconfirmed', override_source='requires loader mapping')
                elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    name = parent + n.name
                    calls = [dict(name=expr(c.func), line=c.lineno) for c in ast.walk(n) if isinstance(c, ast.Call)]
                    symbols.append(dict(id=stable('symbol',rel,name),path=rel,name=name,line=n.lineno,end_line=n.end_lineno,
                                        signature=expr(n.args),returns=expr(n.returns),calls=calls))
                    for d in n.decorator_list:
                        if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in ('get','post','put','patch','delete','head','options','websocket','api_route'):
                            add('api', rel, n.lineno, name+':'+expr(d), symbol=name,
                                method=d.func.attr.upper(), route=expr(d.args[0]) if d.args else None,
                                router=expr(d.func.value), signature=expr(n.args), response=expr(n.returns),
                                keywords={k.arg:expr(k.value) for k in d.keywords}, downstream=calls)
                    # Nested functions are independently navigable, but not counted as API entries.
                    visit(n.body, name+'.')
        visit(tree.body)
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                relations.append(dict(source=rel,target='.'*n.level+(n.module or ''),kind='static_import',line=n.lineno,
                                      symbols=[a.name for a in n.names],evidence_status='source_confirmed'))
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ('include_router','mount','add_api_route','add_middleware','register','register_tool','register_capability','create_task','add_task'):
                add('registration',rel,n.lineno,expr(n),call=expr(n.func),arguments=[expr(a) for a in n.args])
    # A relation to a module proves source connectivity, not loaded runtime identity.
    for r in relations:
        r['target_path'] = modules.get(r['target'])
    assert len({i['id'] for i in items if i['category'] != 'registration'}) == len([i for i in items if i['category'] != 'registration'])
    # Identical register expressions may occur at separate sites; preserve both.
    for i in items:
        if i['category']=='registration': i['id'] += '-'+str(i['line'])
    metadata = dict(inventory_version=1,baseline_id='audit-20261112-b01',roots=ROOTS,
                    excluded_directory_names=sorted(EXCLUDE),parser='Python stdlib ast; text only',
                    limits=['TS/Vue parsed separately in frontend-inventory.json','Dynamic expressions unresolved are retained',
                            'Imports do not prove executable paths','Tests/evidence workspaces excluded as replicas, not dead code'],
                    counts=dict(collections.Counter(i['category'] for i in items)),parse_errors=errors)
    for name,obj in [('inventory',dict(metadata=metadata,items=items)),('relations',relations),('evidence/python-symbols',symbols)]:
        (OUT/(name+'.json')).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')
    with (OUT/'inventory.csv').open('w',encoding='utf-8-sig',newline='') as fh:
        cols=['id','category','path','line','name','usage_status','chain','evidence_status','mapped','unknown']
        writer=csv.DictWriter(fh,fieldnames=cols,extrasaction='ignore');writer.writeheader();writer.writerows(items)
    with (OUT/'relations.csv').open('w',encoding='utf-8-sig',newline='') as fh:
        writer=csv.DictWriter(fh,fieldnames=['source','target','kind','line','evidence_status','target_path'],extrasaction='ignore');writer.writeheader();writer.writerows(relations)
    print(json.dumps(metadata,ensure_ascii=False))


if __name__ == '__main__':
    assert stable('x','a','b') == stable('x','a','b')
    assert stable('x','a','b') != stable('x','a','c')
    scan()
