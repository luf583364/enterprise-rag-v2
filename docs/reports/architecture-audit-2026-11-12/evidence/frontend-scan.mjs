// Read-only inventory; parses source without executing application modules.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const root=process.cwd(), out=path.join(root,'docs/reports/architecture-audit-2026-11-12/evidence');
const require=createRequire(path.join(root,'apps/web/package.json'));
const ts=require('typescript'), vue=require('@vue/compiler-sfc');
const rows=[], files=[], errors=[], relations=[];
const hash=x=>crypto.createHash('sha256').update(x).digest('hex');
const walk=d=>fs.readdirSync(d,{withFileTypes:true}).flatMap(e=>e.isDirectory()?walk(path.join(d,e.name)):[path.join(d,e.name)]);
const add=(category,file,line,name,extra={})=>{const id='FE-'+hash(category+'|'+file+'|'+name+'|'+line).slice(0,12);rows.push({id,category,file,line,name,baseline_id:'audit-20261112-b01',status:'已发现但未证明在当前运行实例可达',evidence_status:'源码确认（语法定位）',chain:[],understanding:'registered-only',unresolved:'动态挂载、真实身份可达性及下游行为尚未逐项核实',...extra});return id;};
for(const abs of walk(path.join(root,'apps/web/src'))){
 const file=path.relative(root,abs).replaceAll('\\','/');
 if(!/\.(ts|vue)$/.test(file)||/\.test\.ts$|\/__fixtures__\//.test(file))continue;
 const raw=fs.readFileSync(abs,'utf8'); files.push({file,sha256:hash(raw),size:Buffer.byteLength(raw)});
 let script=raw, offset=0;
 if(file.endsWith('.vue')){
  const parsed=vue.parse(raw,{filename:file});
  if(parsed.errors.length)errors.push({file,errors:parsed.errors.map(String)});
  const block=parsed.descriptor.scriptSetup??parsed.descriptor.script;
  script=block?.content??'';offset=block?block.loc.start.line-1:0;
  if(/\/views\/|\/pages\//.test(file))add('page',file,1,path.basename(file));
  const tpl=parsed.descriptor.template;
  if(tpl){for(const m of tpl.content.matchAll(/@([\w:.-]+)\s*=\s*"([^"]*)"/g)){
   add('ui-event-binding',file,tpl.loc.start.line+tpl.content.slice(0,m.index).split('\n').length-1,m[1]+': '+m[2],{unresolved:'模板事件绑定已定位；组件事件冒泡、v-if 条件和调用目标待逐项检查'});
  }}
 }
 const sf=ts.createSourceFile(file,script,ts.ScriptTarget.Latest,true,ts.ScriptKind.TS);
 if(sf.parseDiagnostics?.length)errors.push({file,errors:sf.parseDiagnostics.map(d=>ts.flattenDiagnosticMessageText(d.messageText,' '))});
 const line=n=>sf.getLineAndCharacterOfPosition(n.getStart(sf)).line+1+offset;
 function visit(n){
  if(ts.isImportDeclaration(n)&&ts.isStringLiteral(n.moduleSpecifier))relations.push({from:file,to:n.moduleSpecifier.text,kind:'static-import',line:line(n),type_only:!!n.importClause?.isTypeOnly});
  if(ts.isFunctionDeclaration(n)&&n.name&&(/\/stores\/|\/api\//.test(file)))add(file.includes('/stores/')?'store-function':'api-function',file,line(n),n.name.text,{signature:n.parameters.map(p=>p.getText(sf)).join(', ')});
  if(ts.isCallExpression(n)&&n.expression.getText(sf)==='defineStore')add('store',file,line(n),n.arguments[0]?.getText(sf)??'dynamic');
  if(ts.isCaseClause(n)&&/sseParser|stores\/(chat|dialogue)|api\/business/.test(file))add('event-consumer',file,line(n),n.expression.getText(sf),{chain:['P8'],unresolved:'分支定位已确认；事件生产者和完整 schema 校验另行深读'});
  if((ts.isStringLiteral(n)||ts.isNoSubstitutionTemplateLiteral(n)||ts.isTemplateExpression(n))&&n.getText(sf).match(/^["'`]\/api\//))add('api-url-expression',file,line(n),n.getText(sf));
  if(ts.isObjectLiteralExpression(n)&&(/router\/index|console\/routes|navigation\/registry/.test(file))){
   const props=Object.fromEntries(n.properties.filter(ts.isPropertyAssignment).map(p=>[p.name.getText(sf).replace(/^['"]|['"]$/g,''),p.initializer.getText(sf)]));
   if(props.path||props.to)add(props.path?'route-declaration':'navigation-entry',file,line(n),props.path??props.to,{declaration:props,status:'当前注册/可达，但下游待核实',unresolved:'源码注册已确认；运行实例和能力可达性未核对'});
  }
  ts.forEachChild(n,visit);
 } visit(sf);
}
assert(rows.some(r=>r.category==='store'&&r.name.includes('dialogue')));
assert(rows.some(r=>r.category==='api-url-expression'&&r.name==='"/api/chat"'));
assert(new Set(rows.map(r=>r.id)).size===rows.length);
const counts=Object.fromEntries([...new Set(rows.map(r=>r.category))].sort().map(c=>[c,rows.filter(r=>r.category===c).length]));
const result={baseline_id:'audit-20261112-b01',inventory_version:1,scan_root:'apps/web/src',method:'TypeScript AST + Vue compiler-sfc script extraction; template event bindings by regex',tools:{typescript:ts.version,vue_compiler_sfc:vue.version},excluded:['*.test.ts','__fixtures__','third-party dependencies','build output'],limitations:['API URL expressions are call sites, not unique HTTP routes','Template event scan does not resolve dynamic v-bind or generated components','Static imports are not runtime calls','Route declarations and nav entries may refer to the same page; categories must not be summed as distinct routes'],source_files:files,parse_errors:errors,counts,rows};
fs.writeFileSync(path.join(out,'frontend-inventory.json'),JSON.stringify(result,null,2));
fs.writeFileSync(path.join(out,'frontend-relations.json'),JSON.stringify({baseline_id:result.baseline_id,relations},null,2));
const resolveImport=(from,target)=>{
 let base=target.startsWith('@/')?'apps/web/src/'+target.slice(2):target.startsWith('.')?path.posix.normalize(path.posix.join(path.posix.dirname(from),target)):null;
 if(!base)return null;
 return [base,base+'.ts',base+'.vue',base+'/index.ts'].find(p=>files.some(f=>f.file===p))??null;
};
const deps=from=>relations.filter(r=>r.from===from&&!r.type_only).map(r=>resolveImport(from,r.to)).filter(Boolean);
const routes=[];
for(const row of rows.filter(r=>r.category==='route-declaration')){
 const component=row.declaration.component?.match(/import\("([^"]+)"\)/)?.[1];
 if(component)routes.push({path:row.name.slice(1,-1),component:resolveImport(row.file,component),registration:{file:row.file,line:row.line},condition:row.declaration.meta??null});
}
const consoleFile='apps/web/src/modules/console/routes.ts',consoleText=fs.readFileSync(path.join(root,consoleFile),'utf8');
for(const m of consoleText.matchAll(/"(\/admin\/[^\"]+)":\s*\(\)\s*=>\s*import\("([^\"]+)"\)/g)){
 const nav=rows.find(r=>r.category==='navigation-entry'&&r.name==='"'+m[1]+'"');
 assert(nav,'REAL_PAGES needs registered nav: '+m[1]);
 routes.push({path:m[1],component:resolveImport(consoleFile,m[2]),registration:{file:consoleFile,line:consoleText.slice(0,m.index).split('\n').length},condition:nav.declaration.requiredAnyCapabilities,nav_id:nav.id});
}
for(const r of routes){
 if(r.path==='profile')r.path='/admin/profile';
 const reached=new Set(),q=[r.component];
 while(q.length){const f=q.pop();if(!f||reached.has(f))continue;reached.add(f);q.push(...deps(f));}
 r.id='FE-ROUTE-'+hash(r.path).slice(0,12);r.chain=r.path==='/dialogue'?['P1','P4','P6','P7','P8']:r.path==='/knowledge'?['P2','P3']:r.path.includes('sales-bi')||r.path.includes('logistics-bi')?['P5']:[];
 r.status='源码注册及静态依赖已映射；当前运行可达性待验证';
 r.direct_dependencies=deps(r.component);r.api_modules=[...reached].filter(f=>/\/api\//.test(f));
 r.api_call_sites=rows.filter(x=>x.category==='api-url-expression'&&reached.has(x.file)).map(x=>x.id);
 r.unresolved='静态依赖可能包括共享组件未触发的操作；不能据此认定所有 API 在该页面实际调用。页面到 handler 的行为映射仍需核心卡片或运行轨迹。';
}
assert(routes.length===30,'Expected 30 leaf route records from inspected registry');
assert(new Set(routes.map(r=>r.path)).size===routes.length);
fs.writeFileSync(path.join(out,'frontend-route-map.json'),JSON.stringify({baseline_id:result.baseline_id,route_count:routes.length,page_files:new Set(routes.map(r=>r.component)).size,routes},null,2));
console.log(JSON.stringify({files:files.length,counts,parse_errors:errors.length,relations:relations.length}));
