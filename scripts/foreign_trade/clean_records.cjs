// Offline derived views. The production classifier, original files and databases stay unchanged.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const assert = require('node:assert/strict');
const root = process.env.FOREIGN_TRADE_WORK_DIR || __dirname;
const policy = JSON.parse(fs.readFileSync(path.join(__dirname,'policy.json'),'utf8'));
const baseSource = fs.readFileSync(path.join(__dirname,'base-classifier.cjs'),'utf8');
const base = new Function(baseSource+';return {annotateProduct,productEvidence,productPatterns,productTypes};')();
const hash = value => crypto.createHash('sha256').update(value).digest('hex');
const ruleHash = hash(fs.readFileSync(__filename,'utf8')+'\0'+baseSource+'\0'+JSON.stringify(policy));
const present = v => v!==null && v!==undefined && String(v).trim()!=='';
const string = v => present(v)?String(v).trim():null;
const finite = v => typeof v==='number' && Number.isFinite(v) && v>=0 ? v : null;
const unique = values => [...new Set(values)];

function dateValue(v) {
  if(!present(v))return null;
  const raw=String(v),compact=/^\d{8}$/.test(raw);
  const day=compact?`${raw.slice(0,4)}-${raw.slice(4,6)}-${raw.slice(6,8)}`:raw.slice(0,10);
  if(!/^\d{4}-\d{2}-\d{2}$/.test(day))return null;
  const parsed=new Date(day+'T00:00:00Z');
  return Number.isFinite(+parsed)&&parsed.toISOString().slice(0,10)===day?day:null;
}

function hsValues(v,sourcePath) {
  return String(v??'').split(/[,;\s]+/).filter(Boolean).map(raw=>{
    const normalized=raw.replaceAll('.','');
    return {raw,source_path:sourcePath,normalized:/^\d{6,10}$/.test(normalized)?normalized:null,hs6:/^\d{6,10}$/.test(normalized)?normalized.slice(0,6):null};
  });
}

function clean(record) {
  const originalDescription=String(record.prod_desc??'');
  let matching=originalDescription;
  const transformations=[],flags=[];
  function replace(id,pattern,replacement=' ') {
    const matches=[...matching.matchAll(new RegExp(pattern.source,pattern.flags.includes('g')?pattern.flags:pattern.flags+'g'))].map(m=>m[0]);
    if(matches.length){matching=matching.replace(pattern,replacement);transformations.push({rule:id,matched_text:unique(matches),replacement});}
  }
  replace('repair_known_broken_packaging_word',/\bjumb\s+o\s+bags?\b/gi,'JUMBO BAGS');
  replace('repair_known_broken_bag_word',/\bb\s+ags\b/gi,'BAGS');
  replace('repair_known_broken_material_word',/\bpolypropy\s+lene\b/gi,'POLYPROPYLENE');
  replace('repair_known_broken_product_word',/\bba\s+sket(s?)\b/gi,'basket$1');
  replace('isolate_notification_party_tail',/\b(?:(?:2nd|second|also)\s+notify|notify\s+party)\b[\s\S]*$/gi);
  replace('isolate_ams_aci_fee_pp',/\b(?:ams(?:\s*\/\s*aci)?|aci)\s+p\s*p\b/gi);
  replace('isolate_freight_charge_pp',/\b(?:(?:all\s+)?charges?|freight|flete|frete|fracht|fret)\s+(?:(?:charges?|prepaid|collect|paid)\s+)?p\s*p\b/gi);
  replace('isolate_shipping_fee_code_pp',/\b(?:ctr|ips|lpc|oca)\s*\d+(?:\s*\+?\s*(?:ctr|ips|lpc|oca)\s*\d+)*\s*\+?\s*pp\b\+?/gi);
  replace('isolate_environment_fee_pp',/\benvironment\s+fee\b[^.;]{0,65}?\bpp\b/gi);
  replace('isolate_shipper_owned_container',/\bshipper[s']*\s+owned\s+containers?\b/gi);
  replace('isolate_transport_container_size',/\b(?:\d+\s*x\s*)?(?:20|40|45)\s*['’]?\s*(?:ft|feet|foot)?\s*(?:hc|hq|gp|dc)?\s*(?:fcl\s*)?containers?\b/gi);
  if(/\b(?:resin|copolymer|homopolymer|granules?|pellets?)\b/i.test(matching)&&/\b(?:packed|packing|pallets?|packages?)\b|\d+\s*x\s*\d+\s*kg/i.test(matching)){
    replace('isolate_explicit_sized_resin_packaging',/\b\d+(?:\s*x\s*\d+)?(?:\.\d+)?\s*(?:kg|kgs|lb|lbs)\s+(?:PE|PP)\s+(?:bags?|sacks?)\b/gi);
  }
  const input={...record,prod_desc:matching};
  const before=base.annotateProduct(record),after=base.annotateProduct(input),e=base.productEvidence(input);
  const hasMaterial=e.materials.length>0;
  const rawEvidence=e.hsRaw||Boolean(e.raw);
  const attributes=[];
  if(/\b(?:master\s*batch|masterbatch)\b/i.test(matching))attributes.push('masterbatch_related');
  if(/\b(?:compound|modified|talc|lgf\d*|gf\d+|pp\s*\+\s*t\d+)\b/i.test(matching))attributes.push('modified_or_filled_candidate');
  if(/\b(?:recycled|recycle|pcr)\b/i.test(matching))attributes.push('recycled_candidate');
  if(/\b(?:copolymer|copolimero|copolymere)\b/i.test(matching))attributes.push('copolymer_text');
  if(/\b(?:homopolymer|homopolimero|homopolymere)\b/i.test(matching))attributes.push('homopolymer_text');
  // Packaging with an explicit package size must not become a second cargo material.
  const materialScope=matching.replace(/\b\d+(?:\s*x\s*\d+)?(?:\.\d+)?\s*(?:kg|kgs|lb|lbs)\s+(?:PE|PP)\s+(?:bags?|sacks?)\b/gi,' ')
    .replace(/\bPET(?=\s+BAGS?\s+MATERIAL\s*:\s*(?:PP|POLYPROPYLENE)\b)/gi,'PET_USE');
  const materialCodes=unique([...materialScope.matchAll(/\b(PA6(?:6)?|ABS|PE|PET|PVC|PBT|POM|EVA|TPU|MF)\b/gi)].map(m=>m[0].toUpperCase()));
  if(rawEvidence&&hasMaterial&&materialCodes.length){flags.push('原料描述同时出现其他材料代码，需核对商品行或成分：'+materialCodes.join('/'));}
  const mixedList=rawEvidence&&hasMaterial&&((matching.match(/\b(?:labels?|stickers?|blister\s+cover|carbon\s+tape|markers?|pens?|ornaments?|decorative|simulation\s+plants)\b/gi)||[]).length>=2);
  if(mixedList)flags.push('原料词与多种制品清单并存，需拆分商品并核对材料归属');
  const productKinds=segment=>unique([
    [/\b(?:resin|pellets?|granules?)\b/i,'raw'],[/\b(?:sprayer|washing\s+machine|incubator)\b/i,'equipment'],
    [/\b(?:fabric|cloth|carpet)\b/i,'textile'],[/\b(?:toys?|playsets?)\b/i,'toys'],
    [/\b(?:chairs?|furniture|tables?)\b/i,'furniture'],[/\b(?:baskets?|bathtubs?|trays?)\b/i,'household'],
  ].filter(([pattern])=>pattern.test(segment)).map(([,kind])=>kind));
  const goodsSegments=matching.split(/[,;\n]+/).map(segment=>productKinds(segment)).filter(kinds=>kinds.length);
  if(hasMaterial&&goodsSegments.length>1&&unique(goodsSegments.flat()).length>1)flags.push('多个商品子句含不同产品大类，PP材料不能赋给全部商品');
  if(rawEvidence&&hasMaterial&&/\bresin\s+(?:ornament|decorative|statue|craft)\b/i.test(matching))flags.push('resin处于装饰制品语境，不能直接视为原料');
  if(hasMaterial&&after.product_family==='unknown'&&after.verification_status!=='conflict'&&/\bpipes?(?:\s+fittings?)?\b/i.test(matching)){
    after.product_family='pipe_fitting';after.product_name='管材/管件候选';after.product_group='downstream';
    after.product_basis='商品描述含管材及PP材料词；制品候选，未人工核验';
    after.verification_status='rule-candidate';after.analysis_eligible=true;
    after.review_flags=after.review_flags.filter(x=>x!=='具体产品未识别');
    transformations.push({rule:'recognize_explicit_pipe_product',matched_text:matching.match(/\bpipes?(?:\s+fittings?)?\b/gi)});
  }
  if(hasMaterial&&after.product_family==='unknown'&&after.verification_status!=='conflict'&&/\bfurniture\s+feet\b/i.test(matching)){
    after.product_family='furniture';after.product_name='家具脚候选';after.product_group='downstream';
    after.product_basis='商品描述含家具脚及PP材料词；制品候选，未人工核验';
    after.verification_status='rule-candidate';after.analysis_eligible=true;
    after.review_flags=after.review_flags.filter(x=>x!=='具体产品未识别');
    transformations.push({rule:'recognize_explicit_furniture_feet',matched_text:matching.match(/\bfurniture\s+feet\b/gi)});
  }
  if(!rawEvidence&&hasMaterial&&after.product_group==='downstream'&&materialCodes.length){
    flags.push('制品描述同时出现其他材料代码，需核对各商品材料：'+materialCodes.join('/'));
  }
  const food=/\b(?:rice|coconuts?|cumin\s+seeds?|red\s+chill?ies)\b/i.exec(matching);
  const pp=/\b(?:pp|bopp|polypropylene)\b/i.exec(matching);
  const foodPackaging=food&&pp&&food.index<pp.index&&/\b(?:packed|packing|packaged|per)\b[^.;]{0,150}\b(?:pp|bopp|polypropylene)\b[^.;]{0,55}\b(?:bags?|sacks?|woven)\b/i.test(matching);
  if(foodPackaging){
    after.product_group='suspected';after.pp_context='packaging';after.material_evidence='unknown';
    after.product_family='non_pp_goods';after.product_name='食品/农产品描述，PP为包装线索';
    after.analysis_eligible=false;after.verification_status='needs-evidence';
    after.product_basis='PP描述位于食品/农产品包装语境，缺少货物本身为PP商品的证据';
    flags.push('PP是被包装货物的包装线索，不计入PP商品默认范围');
  }
  if(flags.length&&!foodPackaging){after.verification_status='conflict';after.analysis_eligible=false;}
  after.review_flags=unique([...after.review_flags,...flags]);
  if(!hasMaterial&&!e.hsRaw){after.analysis_eligible=false;}
  after.human_verified=false;
  let bucket;
  if(foodPackaging||(!hasMaterial&&!e.hsRaw))bucket='outside_pp_default';
  else if(after.verification_status==='conflict'||!after.analysis_eligible)bucket='review_required';
  else if(['hs-raw','text-raw'].includes(after.product_group)&&after.product_family==='raw')bucket='raw_material_candidate';
  else if(after.product_group==='downstream')bucket='finished_product_candidate';
  else bucket='review_required';
  if(bucket==='outside_pp_default'&&transformations.some(x=>x.rule.startsWith('isolate_')&&x.rule.endsWith('_pp'))){
    after.pp_context='logistics';after.product_basis='已隔离物流/费用中的PP，货物本身没有足够PP材料证据';
  }
  const other=record.others&&typeof record.others==='object'?record.others:{};
  const topHs=hsValues(record.hs_code,'hs_code'),nestedHs=[];
  for(const [i,c] of (Array.isArray(other.containers)?other.containers:[]).entries()){
    for(const [j,h] of (Array.isArray(c.harmonized)?c.harmonized:[]).entries())nestedHs.push(...hsValues(h.hsCode,`others.containers[${i}].harmonized[${j}].hsCode`));
  }
  const issues=[];
  for(const key of ['buyer_t','supplier_t','hs_code','date'])if(!present(record[key]))issues.push({field:key,reason:'来源未提供；不填零或猜测'});
  const dates={};
  for(const [key,value] of Object.entries({source_date:record.date,source_update_date:other.updateDate,source_run_date:other.runDate,estimated_arrival_date:other.estimatedArrivalDate})){
    dates[key]=dateValue(value);
    if(present(value)&&dates[key]===null)issues.push({field:key,reason:'日期格式无效；保留原值'});
  }
  const scoped=record.data_source===policy.source;
  const weight=finite(record.weight);
  if(weight===null)issues.push({field:'weight',reason:'未提供非负有限数值；不补猜重量'});
  if(!scoped)issues.push({field:'data_source',reason:'本次T与USD口径未覆盖此来源'});
  const entity=(role)=>({source_id:string(record[role+'_id']),name_original:record[role+'_t']??null,
    name_matching:string(record[role+'_t'])?.replace(/\s+/g,' ').toUpperCase()??null,
    identity_key:present(record[role+'_id'])?JSON.stringify([record.data_source,'id',String(record[role+'_id'])]):present(record[role+'_t'])?JSON.stringify([record.data_source,'name',String(record[role+'_t']).trim().replace(/\s+/g,' ').toUpperCase()]):null,
    role_basis:'source_declared',business_role:'unverified',
    logistics_name_hint:/\b(?:logistics|shipping|freight|forwarding|express|sea\s*air)\b/i.test(String(record[role+'_t']??''))});
  const buyer=entity('buyer'),supplier=entity('supplier');
  const cleaned={...record,_cleaning:{
    version:policy.version,rule_hash:ruleHash,base_rule_hash:hash(baseSource),human_verified:false,
    description_matching:matching,description_original_unchanged:true,
    classification_before:before,classification_after:after,product_attributes:attributes,
    default_business_bucket:bucket,normalization_actions:transformations,
    normalized:{source_record_id:String(record.id),dates,date_business_role:'provider_definition_pending',timezone:null,
      supplier,buyer,source_parties_same_id:present(record.supplier_id)&&record.supplier_id===record.buyer_id,
      hs_codes_top:topHs,hs_codes_nested:nestedHs,hs6_top:unique(topHs.map(h=>h.hs6).filter(Boolean)),
      container_numbers:unique(String(record.container_no??'').split(',').map(s=>s.trim()).filter(Boolean)),
      nested_containers_provided:Array.isArray(other.containers),
      origin_country_code:string(record.orig_country_code)?.toUpperCase()??null,
      destination_country_code:string(record.dest_country_code)?.toUpperCase()??null,
      country_role:'source_route_fields_not_global_export_reporter_partner',
      quantity_value:finite(record.quantity),quantity_unit_original:string(record.quantity_unit),
      reported_weight_value:weight,reported_weight_t:scoped?weight:null,weight_unit:scoped?policy.weight_unit:null,
      weight_unit_basis:scoped?policy.weight_unit_basis:null,weight_value_scale:1,weight_type:policy.weight_type,
      currency:scoped?policy.currency:null,currency_basis:scoped?policy.currency_basis:null,amount_usd:null,unit_price_usd_per_t:null,
      bill_type:string(other.billType),retained_on_board_hint:/\bFROB\b/i.test(String(other.billType??''))},
    application:{observed_product_family:after.product_family,verified_end_use:null,pp_consumption_t:null,interpretation:policy.trade_change_interpretation},
    eligibility:{local_record_observation:present(record.id)&&present(record.data_source),
      pp_raw_material_record:bucket==='raw_material_candidate',pp_finished_product_record:bucket==='finished_product_candidate',
      buyer_followup_lead:bucket==='raw_material_candidate'&&present(buyer.name_original),
      verified_end_buyer:false,pp_export_tonnage:false,export_unit_price:false,global_or_china_export_ranking:false,verified_pp_consumption:false},
    limitations:unique(['仅本地已保存美国海运相关记录的局部观察','机器规则结果，未人工核验','没有金额，不能计算均价','主分单及商品重量归属未全部确认，不将原始重量简单相加为PP出口吨数',
      ...(buyer.logistics_name_hint?['买方名称有物流语义线索，真实商业角色待核']:[]),
      ...(attributes.length?['产品属性是文字候选，不代表纯度或性能认证']:[])]),
    issues
  }};
  return cleaned;
}

function run(batchName){
  const inputPath=path.join(root,'raw',batchName+'.json');
  const inputBytes=fs.readFileSync(inputPath);
  const records=JSON.parse(inputBytes);
  const output=path.join(root,'cleaned',batchName);
  fs.mkdirSync(output,{recursive:true});
  const result=[],changes=[],counts={},changeTypes={},seen=new Set();
  for(const [i,r] of records.entries()){
    assert.equal(typeof r.id,'string');
    const key=JSON.stringify([r.data_source,r.id]);assert.ok(!seen.has(key),'Duplicate source record');seen.add(key);
    const c=clean(r),d=c._cleaning;
    d.source_reference={raw_file:`raw/${batchName}.json`,raw_array_index:i,record_id:r.id,data_source:r.data_source,raw_record_sha256:hash(JSON.stringify(r))};
    const restored={...c};delete restored._cleaning;assert.deepEqual(restored,r);
    assert.equal(d.normalized.reported_weight_t,finite(r.weight));
    assert.equal(d.normalized.weight_unit,'T');assert.equal(d.normalized.currency,'USD');
    assert.equal(d.normalized.amount_usd,null);assert.equal(d.normalized.unit_price_usd_per_t,null);
    assert.equal(d.human_verified,false);assert.equal(d.classification_after.human_verified,false);
    counts[d.default_business_bucket]=(counts[d.default_business_bucket]||0)+1;
    const changed=['product_group','product_family','material_evidence','pp_context','verification_status','analysis_eligible'].filter(k=>JSON.stringify(d.classification_before[k])!==JSON.stringify(d.classification_after[k]));
    if(changed.length)changes.push({record_id:r.id,data_source:r.data_source,raw_array_index:i,changed_fields:changed,before:d.classification_before,after:d.classification_after,description_original:r.prod_desc,matching:d.description_matching,actions:d.normalization_actions,bucket:d.default_business_bucket});
    for(const action of d.normalization_actions)changeTypes[action.rule]=(changeTypes[action.rule]||0)+1;
    result.push(c);
  }
  assert.equal(result.length,records.length);
  for(const bucket of ['raw_material_candidate','finished_product_candidate','review_required','outside_pp_default']){
    fs.writeFileSync(path.join(output,bucket+'.json'),JSON.stringify(result.filter(c=>c._cleaning.default_business_bucket===bucket),null,2),'utf8');
  }
  fs.writeFileSync(path.join(output,'records.json'),JSON.stringify(result,null,2),'utf8');
  fs.writeFileSync(path.join(output,'changes.json'),JSON.stringify(changes,null,2),'utf8');
  const report={version:policy.version,rule_hash:ruleHash,base_rule_hash:hash(baseSource),batch:batchName,input_sha256:hash(inputBytes),
    source_record_count:records.length,cleaned_record_count:result.length,deleted_records:0,business_bucket_counts:counts,
    classification_changed_records:changes.length,normalization_action_counts:changeTypes,
    missing_buyer_name:result.filter(c=>!present(c.buyer_t)).length,missing_supplier_name:result.filter(c=>!present(c.supplier_t)).length,
    invalid_or_missing_weight:result.filter(c=>c._cleaning.normalized.reported_weight_t===null).length,
    weight_unit:'T',weight_value_scale:1,currency:'USD',amount_available_records:0,unit_prices_computed:0,human_verified_added:0,
    coverage_notice:policy.coverage_notice,no_data_message:policy.no_data_message,policy,
    limitations:['本次是试洗子集，不能据此推算总体趋势或市场份额','分类变化不是准确率提升的证明','重量按负责人T口径原数值保留，不进行kg到T的缩放','币种为负责人暂定口径，来源没有金额或结算事实','应用场景只作需求线索；没有证据时不生成实际消耗量']};
  assert.equal(Object.values(counts).reduce((a,b)=>a+b,0),records.length);
  fs.writeFileSync(path.join(output,'report.json'),JSON.stringify(report,null,2),'utf8');
  console.log(JSON.stringify({batch:batchName,records:result.length,changed:changes.length,buckets:counts,weight_unit:'T',currency:'USD'}));
  return {records:result,report};
}

if(require.main===module){
  const batch=process.argv[2];
  assert.ok(['batch100','batch10000'].includes(batch),'Specify batch100 or batch10000');
  if(batch==='batch10000'){
    const gate=JSON.parse(fs.readFileSync(path.join(root,'cleaned/batch100/validation.json'),'utf8'));
    assert.equal(gate.passed,true,'First batch must pass validation');
    assert.equal(gate.rule_hash,ruleHash,'The first batch must pass with the exact same rule version');
  }
  run(batch);
}
module.exports={clean,dateValue,hsValues,run,ruleHash};
