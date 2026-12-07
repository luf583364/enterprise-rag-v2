// Isolated pure parser reproduction: no HTTP, model, application startup or state mutation.
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const root=process.cwd(),out=path.join(root,'docs/reports/architecture-audit-2026-11-12/evidence');
const require=createRequire(path.join(root,'apps/web/package.json'));
const esbuild=require('esbuild');
const built=await esbuild.build({entryPoints:[path.join(root,'apps/web/src/utils/sseParser.ts')],bundle:true,write:false,format:'cjs',platform:'node',metafile:true,logLevel:'silent'});
const inputs=Object.keys(built.metafile.inputs);
assert(inputs.every(p=>p.startsWith('apps/web/src/utils/')));
assert(Object.values(built.metafile.outputs).every(p=>p.imports.length===0));
const context={module:{exports:{}},exports:null,URL};context.exports=context.module.exports;
vm.runInNewContext(built.outputFiles[0].text,context,{timeout:1000});
const {SseParser}=context.module.exports;
const start='event: start\ndata: {"type":"start","request_id":"audit-parser","session_id":"audit-session","timestamp":"2026-11-12T00:00:00Z"}\n\n';
const done='event: done\ndata: {"type":"done","request_id":"audit-parser","latency_ms":15000}\n\n';
const scenarios=[
 {id:'FE-PROBE-01',name:'ordinary start/done',chunks:[start,done]},
 {id:'FE-PROBE-02',name:'blank keepalive control (existing frontend test shape)',chunks:[start,'\n\n',done]},
 {id:'FE-PROBE-03',name:'exact bounded_agent_online.observe comment heartbeat',chunks:[start,': keep-alive\n\n',done]},
 {id:'FE-PROBE-04',name:'comment heartbeat split across chunks',chunks:[start,': keep-','alive\n','\n',done]},
];
for(const s of scenarios){
 const parser=new SseParser();s.events=[];s.status='passed';
 try{for(let i=0;i<s.chunks.length;i++){s.last_chunk=i;s.events.push(...parser.feed(s.chunks[i]).map(e=>e.type));}s.events.push(...parser.finish().map(e=>e.type));}
 catch(e){s.status='rejected';s.error={name:e.name,code:e.code,message:e.message};}
}
assert(scenarios[0].status==='passed'&&scenarios[1].status==='passed');
assert(scenarios[2].error?.message==='SSE block missing event field');
assert(scenarios[3].error?.message==='SSE block missing event field');
const source_files=[...inputs,'apps/api/app/application/orchestration/bounded_agent_online.py'].map(file=>({file,sha256:crypto.createHash('sha256').update(fs.readFileSync(path.join(root,file))).digest('hex')}));
const result={baseline_id:'audit-20261112-b01',observed_at:new Date().toISOString(),kind:'isolated pure source parser reproduction',live_business_requests:0,backend_started:false,esbuild_version:esbuild.version,source_files,scenarios,conclusion:'Exact backend comment heartbeat is rejected by current frontend parser. This proves contract mismatch in isolated execution, not that a particular live user request reached this branch.'};
fs.writeFileSync(path.join(out,'frontend-parser-probe.json'),JSON.stringify(result,null,2));
console.log(JSON.stringify(result,null,2));
