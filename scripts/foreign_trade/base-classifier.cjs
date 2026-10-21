
  const hsCodes=r=>r.hs6||[...new Set(String(r.hs_code||'').split(/[,;\s]+/).map(code=>code.replace(/\./g,'')).filter(code=>/^\d{6,10}$/.test(code)).map(code=>code.slice(0,6)))];
  const pp=r=>hsCodes(r).some(code=>code==='390210'||code==='390230');
  const productDictionary={
    // Literal product names, not country guesses: EN, ES, PT, FR, DE, IT, TR, ID, VI, ZH, JA, KO, RU.
    material:['pp','p p','polypropylene','poly propylene','polypropylen','polypropyleen','polypropylène','polipropileno','polipropilene','polipropilen','polipropilena','polypropylenes','聚丙烯','丙烯共聚物','ポリプロピレン','폴리프로필렌','полипропилен','полипропилена','полипропиленовый','полипропиленовая','полипропиленовые'],
    raw:['resin','resins','pellet','pellets','granule','granules','granulate','granulated','granulat','granulate','granulato','granulati','granul','granüller','resina','resinas','résine','résines','resine','harz','harze','granza','granzas','gránulo','gránulos','granuli','grânulos','homopolymer','homopolymers','copolymer','copolymers','homopolímero','copolímero','homopolimero','copolimero','homopolymère','copolymère','homopolymere','copolymere','kopolymer','hat nhua','hat pp','树脂','樹脂','颗粒','顆粒','粒料','ペレット','수지','펠릿','гранулы','гранул','смола'],
    finished:['rope','ropes','cord','cords','twine','twines','raffia','rafia','cuerda','cuerdas','soga','sogas','cordel','cordeles','cordón','cordones','cabuya','cabuyas','corda','cordas','cordão','cordões','corde','cordes','ficelle','ficelles','seil','seile','schnur','schnüre','spago','spaghi','halat','halatlar','tali','day thung',
      'film','films','sheet','sheets','woven','nonwoven','non woven','fabric','fabrics','cloth','mat','mats','pad','pads','película','películas','lámina','láminas','tecido','tecidos','tecido nao tecido','tissu','tissus','feuille','feuilles','folie','folien','gewebe','vlies','pellicola','pellicole','tessuto','tessuti','lembaran','vai khong det',
      'bag','bags','sack','sacks','bolsa','bolsas','saco','sacos','sac','sacs','sacco','sacchi','beutel','beuteln','tüte','tüten','torba','torbalar','karung','kantong','bao bi','strapping','zuncho','zunchos','fleje','flejes','fita','fitas','umreifungsband','reggia',
      'container','containers','storage box','storage boxes','box','boxes','jar','jars','basket','baskets','cup','cups','lid','lids','bottle','bottles','bowl','bowls','tray','trays','toilet','trash can','trash cans','rack','racks','holder','holders','reel','reels','saucer','saucers','caja','cajas','recipiente','recipientes','caixa','caixas','boîte','boîtes','flasche','flaschen','behälter','scatola','scatole','contenitore','contenitori',
      'tape','tapes','folder','folders','file splint','file splints','page pocket','page pockets','card case','card cases','barrel','barrels','bucket','buckets','fish tank','fish tanks','wheel chock','wheel chocks','strap','straps','fence','fences','water dispenser','water dispensers','auto body parts','food can','food cans','bathtub','bathtubs','yarn','yarns','carpet','carpets','honeycomb board','honeycomb boards','protective net','protective nets','hub cap','hub caps','pet basin','pet basins','foot tub','foot tubs','backboard','backboards',
      'drawing board','drawing boards','locker','lockers','sealed can','sealed cans','chair','chairs','stool','stools','cleaning kit','cleaning kits','pet house','pet houses','plastic strips','strips','silla','sillas','taburete','taburetes','cadeira','cadeiras','chaise','chaises','stuhl','stühle','画板','储物柜','儲物櫃','椅子','凳子','密封罐',
      'rug','rugs','dinner plate','dinner plates','feeding trough','feeding troughs','feeding tools','storage bin','storage bins','storage cabinet','storage cabinets','bookshelf','bookshelves','play set','play sets','playset','playsets','balance board','balance boards','bigbag','bigbags','fibc','steps','ladder','ladders','furniture mover','furniture movers','balloon','balloons','cage','cages','incubator','incubators','餐盘','餐盤','储物箱','儲物箱','书架','書架','玩具套装',
      'cinta adhesiva','cintas adhesivas','carpeta','carpetas','fita adesiva','fitas adesivas','pasta de arquivo','pastas de arquivo','ruban adhesif','rubans adhesifs','chemise de classement','chemises de classement','klebeband','klebebänder','aktenordner','胶带','膠帶','文件夹','文件夾','纱线','紗線','地毯','胶桶','膠桶','テープ','ファイル','테이프','파일 폴더',
      '绳','繩','编织','編織','织物','織物','无纺','不織布','薄膜','片材','板材','袋','收纳盒','收納盒','容器','垫','墊','ロープ','ひも','紐','フィルム','シート','袋','容器','로프','끈','필름','시트','부직포','포대','봉투','용기','веревка','веревки','канат','канаты','шпагат','мешок','мешки','пленка','пленки','ткань','нетканый']
  };
  const productText=s=>String(s??'').normalize('NFKD').replace(/\p{M}/gu,'').toLowerCase().replace(/[-_/]+/g,' ').replace(/\s+/g,' ').replace(/\bpp(\d{1,3}(?:\.\d+)?)\s*%/gu,(all,n)=>Number(n)<=100?'pp '+n+'%':all).trim();
  const productPattern=terms=>{const words=[...new Set(terms.map(productText))].sort((a,b)=>b.length-a.length);const escape=s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');const western=words.filter(s=>/^[\p{Script=Latin}\p{Script=Cyrillic}\s]+$/u.test(s)).map(escape),asian=words.filter(s=>!/^[\p{Script=Latin}\p{Script=Cyrillic}\s]+$/u.test(s)).map(escape);return new RegExp(`(?<![\\p{Script=Latin}\\p{Script=Cyrillic}\\p{N}])(?:${western.join('|')})(?![\\p{Script=Latin}\\p{Script=Cyrillic}\\p{N}])${asian.length?'|'+asian.join('|'):''}`,'u')};
  const productPatterns=Object.fromEntries(Object.entries(productDictionary).map(([key,terms])=>[key,productPattern(terms)]));
  const productOccurrences=Object.fromEntries(Object.entries(productPatterns).map(([key,pattern])=>[key,new RegExp(pattern.source,'gu')]));
  function productGoods(description){
    // ponytail: bounded packaging clauses; complex unsplit goods lines remain review candidates.
    return description.replace(/(?:\bpp\s+(?:cotton|filling cotton)\b|pp\s*棉)/gu,' ').replace(/\b(?:in|with)\s+(?:pp|polypropylene)\s+packaging\b/gu,' ').replace(/\bams\s+(?:pp|p p)\b/gu,' ').replace(/\b(?:packed|packaged|packing in|embalad[oa]s?|envasad[oa]s?|emballe[es]?|verpackt|imballat[oaie])\b(?:(?!\b(?:articles|products|goods)\b)[^.;)]){0,160}/gu,' ').replace(/\b(?:in|en|em|dans)\s+(?:(?:pp|polypropylene|polipropileno)\s+)?(?:bags?|sacks?|bolsas?|sacos?|sacs?)(?:\s+(?:de|of)\s+(?:pp|polypropylene|polipropileno))?\b/gu,' ').replace(/\b\d+(?:\.\d+)?\s*(?:kg|kgs|lb|lbs)\s+(?:pp\s+)?(?:bags?|sacks?|bolsas?|sacos?)\b/gu,' ').replace(/\b(?:bags?|sacks?)\s+of\s+/gu,' ').replace(/\b(?:20|40|45)\s*['’]?\s*(?:ft|feet|foot|hc|hq)?\s*containers?\b(?:\s*\(s\))?/gu,' ').replace(/\bcontainers?\s+(?:no|nos|number|numbers)\b[^.;]{0,60}/gu,' ').replace(/\b(?:freight|flete|frete|fracht|fret)\s+(?:(?:charges?|prepaid|collect|paid)\s+)?(?:pp|p p)\b/gu,' ').replace(/(?:装于|包装于|包装在|упаковано)[^.;。]{0,100}/gu,' ');
  }
  function productEvidence(r){
    const codes=hsCodes(r),description=productText(r.prod_desc),hsRaw=codes.some(code=>code==='390210'||code==='390230');
    const goods=productGoods(description);
    const materials=[...goods.matchAll(productOccurrences.material)];
    const related=type=>{for(const token of goods.matchAll(productOccurrences[type]))for(const material of materials){const a=token.index,b=material.index,left=Math.min(a+token[0].length,b+material[0].length),right=Math.max(a,b);if(right-left<=(material[0]==='pp'?40:80)&&!/[;。]/u.test(goods.slice(left,right)))return {material:material[0],term:token[0]}}return null};
    const rawPair=related('raw'),finishedPair=related('finished'),material=rawPair?.material||finishedPair?.material,raw=rawPair?.term;
    const packingBags=(raw||(hsRaw&&/\b(?:polypropylene|polipropileno|licocene|sabic)\b/.test(description)))&&finishedPair&&/^(?:bags?|bigbags?|sacks?|bolsas?|sacos?)$/.test(finishedPair.term)&&/\b(?:pal[l]?ets?|flecon|octabins?|\d+\s+bags?|jumbo bags?|big bags?|packing\s+\d+\s*kgs?)\b/.test(description)&&!/\b(?:and|y|et|und)\s+(?:pp|polypropylene|polipropileno)\s+(?:bags?|bigbags?|sacks?|bolsas?|sacos?)\b/.test(description);
    const finished=packingBags?null:finishedPair?.term;
    return {codes,description,goods,hsRaw,materials,raw,finished,material,packingBags,cotton:/(?:\bpp\s+(?:cotton|filling cotton)\b|pp\s*棉)/.test(description)};
  }
  function classify(r,evidence=productEvidence(r)){
    const {codes,description,goods,hsRaw,materials,raw,finished,material,cotton}=evidence;
    if(cotton&&!materials.length)return [hsRaw?'review':'unknown','PP cotton 存在填充棉材质歧义；不能凭 PP 判断聚丙烯，需核验材料说明'];
    if(hsRaw){if(codes.some(code=>code!=='390210'&&code!=='390230'))return ['review','目标原料 HS 与其他 HS 并存，需核验多货物行'];if(finished)return ['review',`目标原料 HS 与制品词「${finished}」并存，需核验描述或编码`];return ['hs-raw','HS 包含 390210 / 390230；原料候选，需核验描述']}
    if(raw&&finished)return ['review',`同时识别原料词「${raw}」与制品词「${finished}」，需核验货物行`];
    if(raw)return codes.length?['review',`原料词「${raw}」与非目标 HS 并存，需核验`]:['text-raw',`PP 材料词「${material}」与原料词「${raw}」匹配；缺少有效 HS 佐证`];
    if(finished){if(codes.some(code=>Number(code.slice(0,2))>=1&&Number(code.slice(0,2))<=24))return ['review',`制品词「${finished}」与食品/农产品 HS 并存，需核验是否仅为包装`];return ['downstream',`PP 材料词「${material}」与制品词「${finished}」匹配；不能据此判断原料采购`]}
    if(materials.length)return ['unknown','有 PP 材料词，但未找到同一近距语境中的明确产品词；需人工核验'];
    if(goods!==description&&productPatterns.material.test(description))return ['suspected','PP 仅在已识别的包装或物流语境中出现，缺少货物本身为 PP 产品的证据；仍需核验'];
    if(description)return ['suspected','描述中未识别到独立的 PP 材料词，可能为型号或搜索误命中；仍需核验'];
    return ['unknown','缺少货物描述和明确产品证据；需补充信息'];
  }
  const annotationVersion='product-labels-20261013-v3';
  const annotationLabels={
    product_family:{raw:'原料',stationery:'文具',furniture:'家具',packaging:'包装与容器',film:'薄膜与片材',textile:'织物与地毯',rope:'绳索与纱线',household:'家居用品',toys:'玩具与休闲用品',equipment:'设备与部件',filling:'填充物与宠物用品','other-product':'其他制品',mixed:'多产品待拆分',unknown:'产品未识别'},
    material_evidence:{'pp-explicit':'明确聚丙烯文字证据','pp-abbreviation':'仅 PP 缩写证据','hs-candidate':'HS 原料候选证据','other-explicit':'其他材料文字证据',mixed:'多种材料或混合成分',ambiguous:'材料用语有歧义',unknown:'材料证据不足'},
    pp_context:{goods:'商品材料语境',packaging:'包装语境',logistics:'物流语境',model:'型号或非独立缩写',ambiguous:'材料语境待核实',absent:'未识别 PP 材料词'},
    verification_status:{'rule-candidate':'规则候选','needs-evidence':'待补充证据',conflict:'存在冲突','human-verified':'人工已核验'}
  };
  const productTypes=[
    ['filling','宠物窝/填充物',['pet house','pet houses','stuffing','fiberfill','fibre filling','填充棉','宠物窝']],
    ['stationery','画板',['drawing board','drawing boards','画板']],
    ['stationery','文件夹/内页袋',['folder','folders','file splint','page pocket','carpeta','carpetas','aktenordner','文件夹','文件夾']],
    ['stationery','胶带',['tape','tapes','cinta adhesiva','fita adesiva','ruban adhesif','klebeband','胶带','膠帶']],
    ['furniture','椅子/凳子',['chair','chairs','stool','stools','silla','sillas','taburete','taburetes','cadeira','cadeiras','chaise','chaises','stuhl','stühle','椅子','凳子']],
    ['furniture','储物柜/书架',['locker','lockers','storage cabinet','storage cabinets','bookshelf','bookshelves','储物柜','儲物櫃','书架','書架']],
    ['packaging','密封罐',['sealed can','sealed cans','密封罐']],
    ['rope','绳索/纱线',['rope','ropes','cord','cords','twine','raffia','rafia','cuerda','cuerdas','cordas','seil','halat','tali','yarn','yarns','绳','繩','纱线','紗線','ロープ','로프','канат']],
    ['packaging','袋/容器',['bag','bags','sack','sacks','bigbag','bigbags','fibc','bolsa','bolsas','saco','sacos','sac','sacs','container','containers','jar','jars','bottle','bottles','cup','cups','lid','lids','storage box','storage bin','storage bins','sealed cans','food cans','袋','容器','收纳盒','储物箱','儲物箱']],
    ['film','薄膜/片材',['film','films','sheet','sheets','plastic strips','strips','honeycomb board','película','lámina','folie','pellicola','薄膜','片材','板材','フィルム','필름']],
    ['textile','织物/地毯',['carpet','carpets','rug','rugs','fabric','fabrics','woven','nonwoven','cloth','tecido','tissu','gewebe','tessuto','织物','織物','无纺','地毯','부직포']],
    ['toys','玩具套装/休闲用品',['play set','play sets','playset','playsets','balance board','balance boards','balloon','balloons','玩具套装']],
    ['equipment','设备/孵化器',['incubator','incubators']],
    ['household','桶/家居用品',['barrel','barrels','bucket','buckets','basket','baskets','bowl','bowls','tray','trays','dinner plate','dinner plates','feeding trough','feeding troughs','feeding tools','cage','cages','steps','ladder','ladders','furniture mover','furniture movers','bathtub','mat','mats','pad','pads','rack','holder','fish tank','pet basin','cleaning kit','cleaning kits','桶','垫','墊','餐盘','餐盤']]
  ].map(([family,name,terms])=>({family,name,pattern:productPattern(terms)}));
  const otherMaterialTypes=[
    ['PET',['polyester','聚酯','涤纶','滌綸']],['PE',['polyethylene','polietileno','聚乙烯']],
    ['PVC',['pvc','polyvinyl chloride','聚氯乙烯']],['ABS',['abs','acrylonitrile butadiene styrene']],
    ['PA',['nylon','polyamide','尼龙','尼龍']],['cotton',['cotton','algodon','棉']],['paper',['paper','papel','纸','紙']]
  ].map(([material,terms])=>({material,pattern:productPattern(terms)}));
  function annotateProduct(r){
    const e=productEvidence(r),[group,basis]=classify(r,e),flags=[];
    const productMatches=productTypes.map(type=>({...type,match:type.pattern.exec(e.goods)})).filter(type=>type.match);
    let product=productMatches[0];
    if(e.cotton&&!product)product={family:'filling',name:'填充棉相关产品',match:['pp cotton']};
    let family=product?.family||(e.raw||e.hsRaw?'raw':e.finished?'other-product':'unknown'),name=product?.name||(family==='raw'?'树脂/颗粒原料候选':e.finished||'未识别');
    if((e.raw||(e.hsRaw&&!product))&&!e.finished){family='raw';name='树脂/颗粒原料候选'}
    if(e.raw&&e.finished){family='mixed';name='原料与制品同文，待拆分'}
    if(e.packingBags&&product?.family==='packaging'){family='raw';name='树脂/颗粒原料候选'}
    const ppTerms=[...new Set(e.materials.map(match=>match[0]))],fullPP=ppTerms.some(term=>!/^p\s*p$/.test(term));
    const others=otherMaterialTypes.map(type=>({material:type.material,match:type.pattern.exec(e.goods)})).filter(type=>type.match);
    const components=[...e.description.matchAll(/\b(pp|pe|pet|pvc|abs|ps|pa|polypropylene|polyester|cotton|paper)\s*(\d{1,3}(?:\.\d+)?)\s*%/gu)].filter(match=>Number(match[2])<=100).map(match=>({material:match[1]==='polypropylene'?'PP':match[1]==='polyester'?'PET':match[1].toUpperCase(),percent:Number(match[2])}));
    const componentNames=new Set(components.map(item=>item.material));
    const otherComposition=[...componentNames].some(name=>name!=='PP');
    const otherEvidence=others.length>0||otherComposition;
    const mixed=componentNames.size>1||(ppTerms.length>0&&otherEvidence);
    let material=fullPP?'pp-explicit':ppTerms.length?'pp-abbreviation':otherEvidence?'other-explicit':e.cotton?'ambiguous':e.hsRaw?'hs-candidate':'unknown';
    if(mixed)material='mixed';
    if(e.cotton){flags.push('PP cotton 不能单独作为聚丙烯证据，需核对填充物成分');if(!fullPP&&!otherEvidence)material='ambiguous'}
    const materialNameConflict=ppTerms.length>0&&/\biron cage\b/.test(e.goods);
    if(materialNameConflict){material='ambiguous';flags.push('产品名称含 iron，但材料写为 PP，需核对材质')}
    if(family==='equipment')flags.push('设备描述中的 PP 对应何部件待核实');
    if(mixed)flags.push('出现多种材料；不能视为纯 PP，需核对商品行');
    if(e.codes.length>1)flags.push('多个 HS 编码，需核对是否对应不同货物行');
    const productConflict=e.hsRaw&&family!=='raw'&&family!=='unknown'&&!e.packingBags;
    if(productConflict)flags.push('原料 HS 与具体制品描述并存，需核对编码');
    const hsMaterialConflict=e.hsRaw&&!ppTerms.length&&otherEvidence;
    if(hsMaterialConflict)flags.push('原料 HS 与其他材料描述并存，需核对编码和成分');
    if(group==='review')flags.push(basis);
    const compositionConflict=components.length>1&&components.reduce((sum,item)=>sum+item.percent,0)>100;
    if(compositionConflict)flags.push('描述中成分比例合计超过 100%，可能包含不同商品');
    if(family==='unknown')flags.push('具体产品未识别');
    if(material==='unknown')flags.push('商品材料证据不足');
    const originalMaterial=productPatterns.material.test(e.description);
    let context=ppTerms.length?'goods':e.cotton?'ambiguous':/\b(?:ams|freight|flete|frete)\s+(?:(?:collect|prepaid)\s+)?pp\b/.test(e.description)?'logistics':originalMaterial&&e.goods!==e.description?'packaging':/\b\w*pp\d|\b\d+pp\b/.test(e.description)?'model':'absent';
    if(e.cotton&&!fullPP)context='ambiguous';
    const conflict=group==='review'||mixed||e.codes.length>1||productConflict||materialNameConflict||compositionConflict||hsMaterialConflict;
    const eligible=['hs-raw','text-raw','downstream'].includes(group)&&!conflict&&!e.cotton&&family!=='equipment';
    const status=conflict?'conflict':eligible?'rule-candidate':'needs-evidence';
    return {product_group:group,product_basis:basis,product_family:family,product_name:name,material_evidence:material,pp_context:context,material_components:components,verification_status:status,analysis_eligible:eligible,review_flags:[...new Set(flags)],annotation_evidence:{product_terms:productMatches.map(type=>type.match[0]).slice(0,8),material_terms:ppTerms.concat(others.map(type=>type.match[0])).slice(0,8),hs_codes:e.codes},annotation_rule_version:annotationVersion,human_verified:false};
  }
  