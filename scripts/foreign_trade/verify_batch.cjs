const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const {clean,dateValue,hsValues,ruleHash}=require('./clean_records.cjs');
const root=process.env.FOREIGN_TRADE_WORK_DIR || __dirname,batch=process.argv[2];
assert.ok(['batch100','batch10000','--self-check'].includes(batch));
const fixture=description=>({id:'9007199254740993123',data_source:'IMP_AMERICA_BL_SEA',date:'2026-10-06 00:00:00',prod_desc:description,weight:140,quantity:0,quantity_unit:'PCS',others:{}});
const checks=[];
function check(name,condition){assert.ok(condition,name);checks.push(name);}
let c=clean(fixture('POLYPROPYLENE RESIN PACKED IN 25 KG PE BAGS'));
check('PE packaging does not turn PP resin into mixed cargo',c._cleaning.default_business_bucket==='raw_material_candidate');
c=clean({...fixture('PP COPOLYMER 990 X 25KG PE BAGS'),hs_code:'3902300000'});
check('Resin with explicit PE package size remains a raw candidate',c._cleaning.default_business_bucket==='raw_material_candidate');
c=clean({...fixture('PP COPOLYMER 990 X 25KG PE B AGS ON 18 PALLETS'),hs_code:'3902300000'});
check('Known broken PE packaging word is normalized only in the matching view',c._cleaning.default_business_bucket==='raw_material_candidate'&&c.prod_desc.includes('B AGS'));
c=clean(fixture('SHIPPERS OWNED CONTAINER ALL CHARGE PP ACI CODE SCAC'));
check('Transport container and charge PP are outside goods scope',c._cleaning.default_business_bucket==='outside_pp_default');
c=clean(fixture('1 X 40 HC FCL CONTAINER TOTAL 583 ROLLS PP WOVEN FABRIC'));
check('Shipping container does not override woven fabric family',c._cleaning.classification_after.product_family==='textile');
c=clean({...fixture('PP+LGF40% PA6+GF35%'),hs_code:'390210'});
check('Distinct PP and PA6 cargo materials require review',c._cleaning.default_business_bucket==='review_required');
c=clean(fixture('PP RESIN LABEL STICKER CARTON COVER BLISTER COVER CARBON TAPE'));
check('Resin and multiple listed products require review',c._cleaning.default_business_bucket==='review_required');
c=clean(fixture('SPRAYER,WASHING MACHINE BASE,CLEANING CLOTH,BARRIER FABRIC PP POLYPROPYLENE'));
check('Multiple product clauses do not receive one shared PP classification',c._cleaning.default_business_bucket==='review_required');
c=clean({...fixture('POLYPROPYLENE RESIN (38 JUMB O BAGS X 500 KG)'),hs_code:'390210'});
check('Broken jumbo packaging word does not create a finished-goods conflict',c._cleaning.default_business_bucket==='raw_material_candidate');
c=clean(fixture('PET BAGS MATERIAL: PP'));
check('Pet-use bags are not automatically classified as PET material',c._cleaning.default_business_bucket==='finished_product_candidate'&&c._cleaning.classification_after.verification_status!=='conflict');
c=clean(fixture('BAGS MATERIAL: PET AND PP'));
check('Explicit PET and PP materials still require review',c._cleaning.default_business_bucket==='review_required');
c=clean(fixture('THAI JASMINE RICE PACKED IN 25 KGS PP WOVEN BAGS'));
check('Food packed in PP bags is outside PP goods default',c._cleaning.default_business_bucket==='outside_pp_default');
c=clean(fixture('PP WOVEN BAGS FOR RICE'));
check('PP bags sold as goods are not excluded because of a food-use word',c._cleaning.default_business_bucket==='finished_product_candidate');
c=clean(fixture('PIPES MADE OF PP'));
check('Explicit PP pipe product is recognized',c._cleaning.classification_after.product_family==='pipe_fitting');
c=clean(fixture('PVC PIPES, PVC FITTINGS, CEMENTS 2ND NOTIFY: PP LOGISTICA S DE RL DE CV'));
check('Notify-party company PP does not become pipe material',c._cleaning.default_business_bucket==='outside_pp_default');
c=clean(fixture('PP DUCT PP DUCT ELBOW PVC DRAIN PIPE PP ELECTRIC VALVE'));
check('Recognizing a pipe product does not override an existing material conflict',c._cleaning.default_business_bucket==='review_required'&&c._cleaning.classification_after.verification_status==='conflict');
c=clean(fixture('FURNITURE FEET PP POLYPROPYLENE'));
check('Explicit PP furniture feet are recognized',c._cleaning.classification_after.product_family==='furniture');
c=clean(fixture('MASTER BATCH PP RESIN'));
check('Masterbatch property remains separately identified',c._cleaning.product_attributes.includes('masterbatch_related'));
check('Owner-confirmed T keeps the exact source value',c._cleaning.normalized.reported_weight_t===140&&c.weight===140&&c._cleaning.normalized.weight_unit==='T');
check('Temporary USD policy never creates missing monetary values',c._cleaning.normalized.currency==='USD'&&c._cleaning.normalized.amount_usd===null&&c._cleaning.normalized.unit_price_usd_per_t===null);
check('Zero quantity is preserved instead of treated as missing',c._cleaning.normalized.quantity_value===0);
check('Missing nested containers are accepted',c._cleaning.normalized.nested_containers_provided===false);
check('Invalid dates do not normalize silently',dateValue('20260230')===null&&dateValue('20261012')==='2026-10-12');
check('HS codes retain leading zeros',hsValues('0101210000','hs_code')[0].normalized==='0101210000');
if(batch==='--self-check'){console.log(JSON.stringify({passed:true,checks:checks.length}));process.exit(0);}
const rawPath=path.join(root,'raw',batch+'.json'),resultPath=path.join(root,'cleaned',batch,'records.json');
const raw=JSON.parse(fs.readFileSync(rawPath,'utf8')),records=JSON.parse(fs.readFileSync(resultPath,'utf8'));
check('Input and cleaned record counts match',raw.length===records.length&&records.length===(batch==='batch100'?100:10000));
for(let i=0;i<records.length;i++){
  const r=records[i],copy={...r};delete copy._cleaning;assert.deepEqual(copy,raw[i]);
  assert.equal(r._cleaning.rule_hash,ruleHash);assert.equal(r._cleaning.human_verified,false);
  assert.equal(r._cleaning.normalized.reported_weight_t,typeof r.weight==='number'&&r.weight>=0?r.weight:null);
  assert.equal(r._cleaning.source_reference.record_id,r.id);
  assert.equal(r._cleaning.source_reference.raw_record_sha256,crypto.createHash('sha256').update(JSON.stringify(raw[i])).digest('hex'));
}
checks.push('Every original field and source record hash preserved','All rows use the tested rule version and remain not human-verified');
const buckets=['raw_material_candidate','finished_product_candidate','review_required','outside_pp_default'];
const partition=buckets.flatMap(name=>JSON.parse(fs.readFileSync(path.join(root,'cleaned',batch,name+'.json'),'utf8')));
check('Four business views partition records without dropping or duplicating identities',partition.length===raw.length&&new Set(partition.map(r=>JSON.stringify([r.data_source,r.id]))).size===raw.length);
if(batch==='batch10000'){
 const first=JSON.parse(fs.readFileSync(path.join(root,'cleaned/batch100/records.json'),'utf8'));
 const second=new Map(records.map(r=>[JSON.stringify([r.data_source,r.id]),r]));
 for(const r of first){
  const a={...r._cleaning};delete a.source_reference;
  const b={...second.get(JSON.stringify([r.data_source,r.id]))._cleaning};delete b.source_reference;
  assert.deepEqual(a,b);
 }
 checks.push('The initial 100 occur in the 10000 and receive identical cleaning results');
}
const validation={passed:true,batch,records:records.length,checks,rule_hash:ruleHash};
fs.writeFileSync(path.join(root,'cleaned',batch,'validation.json'),JSON.stringify(validation,null,2),'utf8');
console.log(JSON.stringify({passed:true,batch,records:records.length,checks:checks.length}));
