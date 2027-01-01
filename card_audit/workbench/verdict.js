function setupFeatureEditing(reload){
  if(reload===undefined)reload=true;
  document.querySelectorAll('tr[data-fk]').forEach(function(row){
    var uid=row.dataset.fk;if(!BASE_FEATURE_TEXT[uid])BASE_FEATURE_TEXT[uid]={};
    ['semantic','computed_semantic'].forEach(function(field){
      var el=featureFieldElement(uid,field);if(!el)return;
      if(BASE_FEATURE_TEXT[uid][field]===undefined)BASE_FEATURE_TEXT[uid][field]=currentFeatureField(uid,field);
      if(field==='computed_semantic'){
        el.contentEditable='false';el.classList.add('derived-readonly');el.title='派生文本由官方几何重算；请通过端点修正，不在此独立改写。';
      }else if(!el.dataset.featureEditBound){
        el.dataset.featureEditBound='true';
        el.addEventListener('input',function(){if(NEW_FEATURES[uid])syncNewFeature(uid);saveFeatureEdits();refreshFeatureDirty();updateChangeSummary();});
        el.addEventListener('paste',function(e){
          if(!e.clipboardData)return;e.preventDefault();
          var text=e.clipboardData.getData('text/plain');document.execCommand('insertText',false,text);
        });
      }
    });
  });
  if(!document.getElementById('reset_feature_edits')){
    var saveButton=document.querySelector('button[onclick="save()"]');
    if(saveButton&&saveButton.parentNode){
      var button=document.createElement('button');button.type='button';button.id='reset_feature_edits';button.textContent='重置语义编辑';button.addEventListener('click',resetFeatureEdits);
      saveButton.parentNode.insertBefore(button,saveButton.nextSibling);
    }
  }
  if(reload)loadFeatureEdits();
}
var NEW_FEATURES={},PENDING_DELETIONS={};
function newFeatureKey(){return 'v3_new_features_'+SAMPLE_ID;}
function saveNewFeatures(){return storageSet(newFeatureKey(),JSON.stringify(NEW_FEATURES));}
var TAXONOMY_BASE={},CENTER_EDITS={},BASE_CENTERS={},ADAPTIVE_CENTER={};
function centerKey(){return 'v3_center_edits_'+SAMPLE_ID;}
function centerSame(a,b){return isFinite(a)&&isFinite(b)&&Math.abs(a-b)<=1e-6;}
function adaptiveCenterKey(){return 'v3_adaptive_center_'+SAMPLE_ID;}
function saveCenterEdits(){return storageSet(centerKey(),JSON.stringify(CENTER_EDITS));}
function adaptiveCenterEligible(uid){
  var h=HANDLES[uid],type=(FEATURE_TYPES[uid]||'').toLowerCase();
  return !!(h&&type==='band'&&(NEW_FEATURES[uid]||h.user_created===true||manualFingerprintUnlocked(uid))&&endpointCapability(uid).editable);
}
function adaptiveCenterEnabled(uid){return adaptiveCenterEligible(uid)&&(manualFingerprintUnlocked(uid)?ADAPTIVE_CENTER[uid]===true:ADAPTIVE_CENTER[uid]!==false);}
function manualCenterEligible(uid){var type=manualFingerprintType(uid);return !!(HANDLES[uid]&&manualFingerprintUnlocked(uid)&&(type==='band'||type==='peak'||type==='edge'||type==='transmission_edge'||type==='inflection')&&endpointCapability(uid).editable);}
function centerEditEligible(uid){return adaptiveCenterEligible(uid)||manualCenterEligible(uid);}
function updateStatedCenterDisplay(uid){
  var h=HANDLES[uid];if(!h)return;
  var manual=document.getElementById('manual-center-'+uid);if(manual)manual.value=h.wl;
  var row=document.querySelector('tr[data-fk="'+uid+'"]'),wave=row?row.querySelector('.new-feature-wave'):null;
  if(wave)wave.value=h.wl;
  else if(row&&row.cells&&row.cells[0])row.cells[0].textContent=Number(h.wl).toFixed(6).replace(/0+$/,'').replace(/\.$/,'');
  var er=document.getElementById('er-'+uid);if(er&&er.parentNode&&er.parentNode.firstChild)er.parentNode.firstChild.nodeValue=uid+' @ '+h.wl+'µm: ';
}
function adaptStatedCenterToCR(uid){
  if(!adaptiveCenterEnabled(uid))return false;
  var h=HANDLES[uid],info=continuumRemovedInfo(h.curve,h.L,h.R);if(!info||!isFinite(info.wavelength)||!(h.L<info.wavelength&&info.wavelength<h.R))return false;
  var before=isFinite(BASE_CENTERS[uid])?BASE_CENTERS[uid]:h.wl;
  if(h.wl===info.wavelength){if(!NEW_FEATURES[uid]&&before===h.wl){delete CENTER_EDITS[uid];saveCenterEdits();}updateStatedCenterDisplay(uid);return false;}
  h.wl=info.wavelength;
  if(NEW_FEATURES[uid]){NEW_FEATURES[uid].wavelength=h.wl;saveNewFeatures();}
  else if(before!==h.wl){CENTER_EDITS[uid]={before:before,after:h.wl};saveCenterEdits();}
  else{delete CENTER_EDITS[uid];saveCenterEdits();}
  updateStatedCenterDisplay(uid);updateSeg(uid);return true;
}
function setAdaptiveCenter(uid,enabled){
  if(!adaptiveCenterEligible(uid))return false;
  ADAPTIVE_CENTER[uid]=enabled===true;var raw=storageGet(adaptiveCenterKey()),saved={};try{saved=raw?JSON.parse(raw)||{}:{};}catch(e){saved={};}
  saved[uid]=ADAPTIVE_CENTER[uid];storageSet(adaptiveCenterKey(),JSON.stringify(saved));if(ADAPTIVE_CENTER[uid])adaptStatedCenterToCR(uid);updateChangeSummary();return true;
}
function ensureAdaptiveCenterControl(uid){
  if(!adaptiveCenterEligible(uid))return;
  var er=document.getElementById('er-'+uid),existing=er?er.parentNode.querySelector('.adaptive-center-toggle'):null;
  if(existing){var checkbox=existing.querySelector('input');if(checkbox)checkbox.checked=adaptiveCenterEnabled(uid);return;}
  var label=document.createElement('label');label.className='adaptive-center-toggle';label.style.marginLeft='5px';var input=document.createElement('input');input.type='checkbox';input.id='adaptive-center-'+uid;input.checked=adaptiveCenterEnabled(uid);input.setAttribute('aria-label',uid+' CR中心自适应');input.addEventListener('change',function(){setAdaptiveCenter(uid,input.checked);});label.appendChild(input);label.appendChild(document.createTextNode('CR中心自适应'));er.parentNode.appendChild(label);
}
function centerEditValues(){
  var out={};Object.keys(CENTER_EDITS).forEach(function(uid){var edit=CENTER_EDITS[uid],h=HANDLES[uid];if(!h||NEW_FEATURES[uid]||!centerEditEligible(uid))return;if(centerSame(edit.before,BASE_CENTERS[uid])&&centerSame(edit.after,h.wl)&&!centerSame(edit.before,edit.after))out[uid]={before:edit.before,after:edit.after};});return out;
}
function loadCenterEdits(){
  var raw=storageGet(centerKey());if(!raw)return;var saved;try{saved=JSON.parse(raw)||{};}catch(e){showReviewStatus('中心自适应草稿无法解析，未恢复。',true);return;}
  var stale=0,applied=0,staleEdits={};
  Object.keys(saved).forEach(function(uid){
    var edit=saved[uid];if(!edit||!centerEditEligible(uid))return;
    var before=BASE_CENTERS[uid];
    if(centerSame(before,edit.before)&&!centerSame(edit.before,edit.after)){
      HANDLES[uid].wl=edit.after;CENTER_EDITS[uid]={before:edit.before,after:edit.after};updateStatedCenterDisplay(uid);
    }else if(centerSame(before,edit.after)){applied++;}
    else{stale++;staleEdits[uid]=edit;}
  });
  if(applied){
    var keep={};Object.keys(CENTER_EDITS).forEach(function(uid){keep[uid]=CENTER_EDITS[uid];});
    Object.keys(staleEdits).forEach(function(uid){keep[uid]=staleEdits[uid];});
    storageSet(centerKey(),JSON.stringify(keep));
    showReviewStatus(applied+' 条中心自适应草稿的目标已在当前版本生效，已自动清理。',false);
  }
  if(stale){offerStaleCenterDiscard();showReviewStatus('有 '+stale+' 条中心自适应草稿基于旧版本，未应用。',true);}
}
function discardStaleCenterEdits(){
  var raw=storageGet(centerKey()),saved={};try{saved=raw?JSON.parse(raw)||{}:{};}catch(e){saved={};}
  var kept={};
  Object.keys(saved).forEach(function(uid){
    var edit=saved[uid];if(!edit||!centerEditEligible(uid)){kept[uid]=edit;return;}
    if(centerSame(BASE_CENTERS[uid],edit.before))kept[uid]=edit;
  });
  CENTER_EDITS={};Object.keys(kept).forEach(function(uid){var edit=kept[uid];if(edit&&centerSame(BASE_CENTERS[uid],edit.before)&&!centerSame(edit.before,edit.after))CENTER_EDITS[uid]=edit;});
  var ok=storageSet(centerKey(),JSON.stringify(kept));updateChangeSummary();
  var btn=document.getElementById('discard_stale_centers');if(btn)btn.remove();
  if(ok)showReviewStatus('已丢弃基于旧版本的中心自适应草稿；服务端数据未改动。',false);return ok;
}
function offerStaleCenterDiscard(){
  if(document.getElementById('discard_stale_centers'))return;
  var buttons=document.querySelector('.vb')?document.querySelector('.vb').parentNode:null;if(!buttons)return;
  var btn=document.createElement('button');btn.type='button';btn.id='discard_stale_centers';btn.textContent='丢弃过期中心草稿';
  btn.addEventListener('click',discardStaleCenterEdits);buttons.appendChild(btn);
}
function taxonomyKey(){return 'v3_taxonomy_edits_'+SAMPLE_ID;}
function taxonomyList(value){return String(value||'').split('|').map(function(x){return x.trim();}).filter(function(x){return x;});}
function taxonomyCopy(tax){return {attributions:(tax.attributions||[]).slice(),attribution_modes:(tax.attribution_modes||[]).slice(),origin_classes:(tax.origin_classes||[]).slice(),clark_origin_classes:(tax.clark_origin_classes||[]).slice()};}
function taxonomySame(a,b){return JSON.stringify(taxonomyCopy(a))===JSON.stringify(taxonomyCopy(b));}
function taxonomyFromRow(uid){
  var row=document.querySelector('tr[data-fk="'+uid+'"]'),attribution=row?row.querySelector('.semantic-attribution'):null,match=attribution?attribution.textContent.match(/\[attribution:\s*([^\]]+)\]/):null,attrs=match?taxonomyList(match[1]):[];
  var native=[],clark=[];if(row)Array.prototype.forEach.call(row.querySelectorAll('[data-origin]'),function(el){native.push(el.dataset.origin);});if(row)Array.prototype.forEach.call(row.querySelectorAll('[data-clark-origin]'),function(el){clark.push(el.dataset.clarkOrigin);});
  var disjunctive=row&&Array.prototype.some.call(row.querySelectorAll('.semantic-badges .badge'),function(el){return (el.title||'').includes('析取');});
  return {attributions:attrs,attribution_modes:attrs.length?[disjunctive?'or':'and']:[],origin_classes:native,clark_origin_classes:clark};
}
function taxonomyFromRecord(record){var attrs=record.attributions||[];return {attributions:attrs.slice(),attribution_modes:(record.attribution_modes||(attrs.length?['and']:[])).slice(),origin_classes:(record.origin_classes||[]).slice(),clark_origin_classes:(record.clark_origin_classes||[]).slice()};}
function taxonomyValues(uid){
  var row=document.querySelector('tr[data-fk="'+uid+'"]');if(!row||!row.querySelector('.taxonomy-editor'))return NEW_FEATURES[uid]?taxonomyFromRecord(NEW_FEATURES[uid]):taxonomyCopy(TAXONOMY_BASE[uid]||{attributions:[],attribution_modes:[],origin_classes:[],clark_origin_classes:[]});
  var attrs=taxonomyList(row.querySelector('.taxonomy-attributions').value),mode=row.querySelector('.taxonomy-attribution-mode').value;
  return {attributions:attrs,attribution_modes:attrs.length?[mode]:[],origin_classes:taxonomyList(row.querySelector('.taxonomy-origin').value),clark_origin_classes:taxonomyList(row.querySelector('.taxonomy-clark-origin').value)};
}
function taxonomyError(uid,tax){
  var fields=['attributions','origin_classes','clark_origin_classes'];
  for(var i=0;i<fields.length;i++){var list=tax[fields[i]],seen={};for(var j=0;j<list.length;j++){var token=list[j];if(!token||token.length>100||/[\[\]<>"&\r\n]/.test(token))return uid+' 分类字段含无效文本。';if((fields[i]!=='attributions')&&token.toLowerCase()==='complex')return uid+' complex是形态，不是成因。';if(seen[token])return uid+' 分类字段含重复项 '+token+'。';seen[token]=true;}}
  if(tax.attributions.length&&tax.attribution_modes.length!==1)return uid+' attribution需要and/or关系。';return '';
}
function updateTaxonomyPreview(uid,tax){
  var row=document.querySelector('tr[data-fk="'+uid+'"]');if(!row)return;tax=tax||taxonomyValues(uid);
  var suffix=row.querySelector('.semantic-attribution');if(suffix)suffix.textContent=tax.attributions.length?' [attribution: '+tax.attributions.join('|')+'] ':'';
  var container=row.querySelector('.semantic-badges');if(!container)return;var shapeBadges=Array.prototype.map.call(container.querySelectorAll('[data-shape]'),function(el){return el.cloneNode(true);});container.textContent='';
  function badge(text,value,kind){var el=document.createElement('span');el.className='badge'+(kind?' origin-badge':'');el.textContent=text;if(kind==='native')el.dataset.origin=value;if(kind==='clark')el.dataset.clarkOrigin=value;if(kind==='both'){el.dataset.origin=value;el.dataset.clarkOrigin=value;}el.title=kind==='native'?'数据库原生精细成因分类':kind==='clark'?'Clark 1999 规范成因层':kind==='both'?'原生与 Clark 口径一致':'专家矿物/物相归属';el.style.background=kind==='clark'?'#eef4fb':kind?'#fdf0d8':'#e0f2e6';container.appendChild(el);}
  if(tax.attribution_modes[0]==='or'&&tax.attributions.length>1)badge('→'+tax.attributions.join('|'),'','attribution');else tax.attributions.forEach(function(value){badge('→'+value,value,'attribution');});
  var same=tax.origin_classes.length&&JSON.stringify(tax.origin_classes)===JSON.stringify(tax.clark_origin_classes);
  if(same)tax.origin_classes.forEach(function(value){badge('成因:'+value,value,'both');});else{tax.origin_classes.forEach(function(value){badge('原生:'+value,value,'native');});tax.clark_origin_classes.forEach(function(value){badge('Clark:'+value,value,'clark');});}shapeBadges.forEach(function(el){container.appendChild(el);});
}
function setTaxonomyInputs(uid,tax){var row=document.querySelector('tr[data-fk="'+uid+'"]');if(!row)return;row.querySelector('.taxonomy-attributions').value=tax.attributions.join('|');row.querySelector('.taxonomy-attribution-mode').value=tax.attribution_modes[0]||'and';row.querySelector('.taxonomy-origin').value=tax.origin_classes.join('|');row.querySelector('.taxonomy-clark-origin').value=tax.clark_origin_classes.join('|');updateTaxonomyPreview(uid,tax);}
function ensureTaxonomyEditor(uid){
  var row=document.querySelector('tr[data-fk="'+uid+'"]'),cell=row&&row.cells?row.cells[4]:null;if(!cell||cell.querySelector('.taxonomy-editor'))return;
  var tax=NEW_FEATURES[uid]?taxonomyFromRecord(NEW_FEATURES[uid]):taxonomyFromRow(uid);if(!NEW_FEATURES[uid]&&!TAXONOMY_BASE[uid])TAXONOMY_BASE[uid]=taxonomyCopy(tax);
  if(!cell.querySelector('.semantic-attribution')){var suffix=document.createElement('span');suffix.className='semantic-attribution';cell.appendChild(suffix);}if(!cell.querySelector('.semantic-badges')){var badges=document.createElement('span');badges.className='semantic-badges';cell.appendChild(badges);}
  var editor=document.createElement('div');editor.className='taxonomy-editor';editor.style.cssText='display:grid;grid-template-columns:1fr 70px;gap:3px;margin-top:4px;font-size:10px';
  function input(cls,label,value,placeholder){var wrap=document.createElement('label');wrap.textContent=label;var el=document.createElement('input');el.className=cls;el.value=value;el.placeholder=placeholder;el.style.cssText='width:100%;box-sizing:border-box';el.setAttribute('aria-label',uid+' '+label);wrap.appendChild(el);editor.appendChild(wrap);return el;}
  input('taxonomy-attributions','attribution（|分隔）',tax.attributions.join('|'),'chlorite|Al-rich');
  var modeLabel=document.createElement('label');modeLabel.textContent='关系';var mode=document.createElement('select');mode.className='taxonomy-attribution-mode';[['and','and'],['or','or']].forEach(function(pair){var option=document.createElement('option');option.value=pair[0];option.textContent=pair[1];mode.appendChild(option);});mode.value=tax.attribution_modes[0]||'and';modeLabel.appendChild(mode);editor.appendChild(modeLabel);
  input('taxonomy-origin','原生成因（|分隔）',tax.origin_classes.join('|'),'未声明；留空不等于 overtone');input('taxonomy-clark-origin','Clark规范成因',tax.clark_origin_classes.join('|'),'not_declared');cell.appendChild(editor);
  Array.prototype.forEach.call(editor.querySelectorAll('input,select'),function(el){el.addEventListener('input',function(){if(NEW_FEATURES[uid])syncNewFeature(uid);else{updateTaxonomyPreview(uid);saveTaxonomyEdits();}updateChangeSummary();});el.addEventListener('change',function(){if(NEW_FEATURES[uid])syncNewFeature(uid);else{updateTaxonomyPreview(uid);saveTaxonomyEdits();}updateChangeSummary();});});updateTaxonomyPreview(uid,tax);
}
function taxonomyChanges(){var out={};Object.keys(TAXONOMY_BASE).forEach(function(uid){if(NEW_FEATURES[uid])return;var current=taxonomyValues(uid);if(!taxonomySame(TAXONOMY_BASE[uid],current))out[uid]={before:taxonomyCopy(TAXONOMY_BASE[uid]),after:current};});return out;}
function saveTaxonomyEdits(){return storageSet(taxonomyKey(),JSON.stringify(taxonomyChanges()));}
function setupTaxonomyEditing(){
  document.querySelectorAll('tr[data-fk]').forEach(function(row){var uid=row.dataset.fk;if(NEW_FEATURES[uid]||(row.cells&&row.cells.length>7&&row.cells[7].textContent.includes('user_created')))ensureTaxonomyEditor(uid);});
  var raw=storageGet(taxonomyKey());if(!raw)return;var saved,stale=0;try{saved=JSON.parse(raw)||{};}catch(e){showReviewStatus('分类草稿无法解析，未恢复。',true);return;}
  Object.keys(saved).forEach(function(uid){if(NEW_FEATURES[uid]||!TAXONOMY_BASE[uid])return;var change=saved[uid];if(!change||!change.before||!change.after||!taxonomySame(change.before,TAXONOMY_BASE[uid])){stale++;return;}setTaxonomyInputs(uid,change.after);});if(stale)showReviewStatus('有 '+stale+' 条分类草稿基于旧版本，未应用；请重新复核。',true);
}
function taxonomyValidation(){var errors=[];document.querySelectorAll('tr[data-fk]').forEach(function(row){var uid=row.dataset.fk;if(!row.querySelector('.taxonomy-editor'))return;var error=taxonomyError(uid,taxonomyValues(uid));if(error)errors.push(error);});return errors;}
function nextFeatureUid(){
  var maximum=0;document.querySelectorAll('tr[data-fk]').forEach(function(row){var match=/^F(\d+)$/.exec(row.dataset.fk);if(match)maximum=Math.max(maximum,parseInt(match[1],10));});
  Object.keys(baselineReview().features||{}).forEach(function(uid){var match=/^F(\d+)$/.exec(uid);if(match)maximum=Math.max(maximum,parseInt(match[1],10));});
  if(typeof DELETED_FEATURE_UIDS!=='undefined')DELETED_FEATURE_UIDS.forEach(function(uid){var match=/^F(\d+)$/.exec(uid);if(match)maximum=Math.max(maximum,parseInt(match[1],10));});
  var uid='F'+String(maximum+1).padStart(3,'0');if(document.querySelector('tr[data-fk="'+uid+'"]')||HANDLES[uid])throw new Error('无法分配新特征UID：'+uid);return uid;
}
function newFeatureSentenceIds(uid){return Array.prototype.slice.call(document.querySelectorAll('input[data-new-sentence="'+uid+'"]:checked')).map(function(input){return input.value;});}
function syncNewFeature(uid){
  var record=NEW_FEATURES[uid],row=document.querySelector('tr[data-fk="'+uid+'"]');if(!record||!row)return null;
  var wave=row.querySelector('.new-feature-wave').value.trim(),left=row.querySelector('.new-feature-left').value.trim(),right=row.querySelector('.new-feature-right').value.trim();
  record.wavelength=wave===''?null:+wave;record.feature_type=row.querySelector('.new-feature-type').value;
  record.interval=left===''||right===''?null:[+left,+right];record.curve=+row.querySelector('.new-feature-curve').value;
  record.semantic=row.querySelector('.semantic-text').textContent.trim();record.sentence_ids=newFeatureSentenceIds(uid);
  var tax=taxonomyValues(uid);record.attributions=tax.attributions;record.attribution_modes=tax.attribution_modes;record.origin_classes=tax.origin_classes;record.clark_origin_classes=tax.clark_origin_classes;updateTaxonomyPreview(uid,tax);
  if(HANDLES[uid]){HANDLES[uid].wl=isFinite(record.wavelength)?record.wavelength:(HANDLES[uid].L+HANDLES[uid].R)/2;updateStatedCenterDisplay(uid);updateSeg(uid);}
  saveNewFeatures();return record;
}
function syncNewFeatureFromHandle(uid){
  var record=NEW_FEATURES[uid],h=HANDLES[uid];if(!record||!h)return;
  record.interval=[h.L,h.R];record.curve=h.curve;
  var row=document.querySelector('tr[data-fk="'+uid+'"]');if(row){row.querySelector('.new-feature-left').value=h.L;row.querySelector('.new-feature-right').value=h.R;}
  saveNewFeatures();
}
function newFeaturePayloads(){var out=[];Object.keys(NEW_FEATURES).forEach(function(uid){var record=syncNewFeature(uid);out.push({uid:uid,feature_type:record.feature_type,wavelength:record.wavelength,interval:record.interval,curve:record.curve,semantic:record.semantic,sentence_ids:record.sentence_ids,created_at:record.created_at,status:record.status||'geometry_unresolved',attributions:record.attributions||[],attribution_modes:record.attribution_modes||[],origin_classes:record.origin_classes||[],clark_origin_classes:record.clark_origin_classes||[]});});return out;}
function validateNewFeatures(){
  var errors=[];Object.keys(NEW_FEATURES).forEach(function(uid){
    var record=syncNewFeature(uid),handle=HANDLES[uid];
    if(!record.semantic)errors.push(uid+' 新特征专家语义不能为空。');
    if(record.semantic.includes('[attribution:'))errors.push(uid+' 新特征 attribution 需独立结构化裁定。');
    if(record.feature_type==='band'&&(!isFinite(record.wavelength)))errors.push(uid+' 独立带必须给出有限中心波长。');
    if(!record.interval||record.interval.length!==2||!record.interval.every(isFinite))errors.push(uid+' 请建立有效L/R端点。');
    else{
      var left=record.interval[0],right=record.interval[1],curve=SPECTRA[record.curve];
      if(!curve||!curve.record)errors.push(uid+' 必须选择具有官方记录的参考曲线。');
      else if(!(left<right)||left<curve.x[0]||right>curve.x[curve.x.length-1]||nearestIdx(curve.x,left)>=nearestIdx(curve.x,right))errors.push(uid+' 端点超出曲线或采样索引无效。');
      if(record.wavelength!==null&&(!isFinite(record.wavelength)||!(left<record.wavelength&&record.wavelength<right)))errors.push(uid+' 中心必须严格位于端点内部。');
    }
    if(!handle)errors.push(uid+' 尚未建立端点与指纹，请点击“建立端点”。');
    else if(record.interval&&(handle.L!==record.interval[0]||handle.R!==record.interval[1]||handle.curve!==record.curve))errors.push(uid+' 端点输入已变化，请重新点击“建立端点”。');
  });return errors;
}
function markNewFeatureGeometryEstablished(uid){
  var record=NEW_FEATURES[uid],h=HANDLES[uid];if(!record||!h)return;
  var enabled=fingerprintAvailability(uid);record.status=enabled?'ok':'geometry_unresolved';h.status=record.status;FEATURE_STATUSES[uid]=record.status;
  var row=document.querySelector('tr[data-fk="'+uid+'"]'),status=row?row.querySelector('.new-feature-status'):null;if(status)status.textContent=enabled?'ok | user_created（待官方复核）':'fingerprint_unavailable | user_created';saveNewFeatures();
}
function applyNewFeatureGeometry(uid){
  var record=syncNewFeature(uid),errors=validateNewFeatures().filter(function(text){return text.indexOf(uid+' ' )===0&&text.indexOf('尚未建立')<0&&text.indexOf('端点输入已变化')<0;});
  if(errors.length){showReviewStatus(errors.join(' '),true);return false;}
  var left=record.interval[0],right=record.interval[1],curve=SPECTRA[record.curve];
  HANDLES[uid]={curve:record.curve,L:left,R:right,wl:record.wavelength===null?(left+right)/2:record.wavelength,draggable:true,status:(record.status||'geometry_unresolved'),user_created:true};
  BASE_ENDPOINTS[uid]={L:null,R:null,curve:-1,sensor:'',record:'',measurement:''};
  if(typeof ENDPOINT_CAPABILITIES!=='undefined')ENDPOINT_CAPABILITIES[uid]={editable:true,reason:'provisional_geometry'};
  FINGERPRINT_AVAILABILITY[uid]=true;markNewFeatureGeometryEstablished(uid);setFingerprintVisibility(uid,true);updateDependentRatioAvailability(uid);
  rowTypeDisabled(uid,true);ensureFeatureEndpointArtifacts(uid);setupEndpointEditor(uid);updateSeg(uid);setActiveFeature(uid);
  var ok=saveEnds()&&saveNewFeatures();updateChangeSummary();showReviewStatus(uid+' 已建立待审指纹；仍需填写依据并通过“确认修正”完成服务端复核。',false);return ok;
}
function rowTypeDisabled(uid,disabled){var row=document.querySelector('tr[data-fk="'+uid+'"]'),select=row?row.querySelector('.new-feature-type'):null;if(select)select.disabled=disabled;}
function removeNewFeature(uid){
  if(!NEW_FEATURES[uid])return;
  ['seg-'+uid,'h-'+uid+'-L','h-'+uid+'-R','lab-'+uid].forEach(function(id){var el=document.getElementById(id);if(el)el.remove();});
  var readout=document.getElementById('er-'+uid);if(readout&&readout.parentNode)readout.parentNode.remove();
  var row=document.querySelector('tr[data-fk="'+uid+'"]');if(row)row.remove();
  delete HANDLES[uid];delete BASE_ENDPOINTS[uid];delete BASE_FEATURE_TEXT[uid];delete BASE_FINGERPRINT_JSON[uid];delete BASE_FINGERPRINT_SUMMARY[uid];delete NEW_FEATURES[uid];delete FINGERPRINT_AVAILABILITY[uid];delete BASE_AVAILABILITY[uid];
  if(typeof ENDPOINT_CAPABILITIES!=='undefined')delete ENDPOINT_CAPABILITIES[uid];
  saveEnds();saveNewFeatures();storageSet('v3_fingerprint_availability_'+SAMPLE_ID,JSON.stringify(currentFingerprintAvailability()));updateChangeSummary();showReviewStatus(uid+' 新行已从浏览器草稿删除；未写回生产数据。',false);
}
function deletionKey(){return 'v3_pending_deletions_'+SAMPLE_ID;}
function pendingDeletionPayload(){var out={};Object.keys(PENDING_DELETIONS).forEach(function(uid){out[uid]={confirmed_at:PENDING_DELETIONS[uid].confirmed_at,reason:PENDING_DELETIONS[uid].reason||''};});return out;}
function savePendingDeletions(){return storageSet(deletionKey(),JSON.stringify(pendingDeletionPayload()));}
function applyFeatureDeletion(uid){
  var record=PENDING_DELETIONS[uid],row=document.querySelector('tr[data-fk="'+uid+'"]');if(!record||record.row||!row)return false;
  record.row=row;record.handle=HANDLES[uid]||null;record.reason=record.reason||((document.getElementById('note')||{}).value||'');
  var placeholder=document.createElement('tr');placeholder.dataset.deletionPlaceholder=uid;var cell=placeholder.appendChild(document.createElement('td'));cell.colSpan=8;cell.textContent=uid+' 已标记删除，尚未写回。删除理由：';var reason=document.createElement('input');reason.className='deletion-reason';reason.style.cssText='width:55%;margin:0 6px;padding:3px';reason.placeholder='删除理由（必填）';reason.setAttribute('aria-label',uid+' 删除理由');reason.value=record.reason;reason.addEventListener('input',function(){PENDING_DELETIONS[uid].reason=reason.value;var note=document.getElementById('note');if(note&&(Object.keys(PENDING_DELETIONS).length===1||!note.value.trim())){note.value=reason.value;storageSet(noteKey(),note.value);}savePendingDeletions();updateChangeSummary();});cell.appendChild(reason);PENDING_DELETIONS[uid].reason=record.reason;var restore=document.createElement('button');restore.type='button';restore.textContent='恢复此行';restore.addEventListener('click',function(event){event.stopPropagation();restoreFeatureDeletion(uid);});cell.appendChild(restore);record.placeholder=placeholder;row.replaceWith(placeholder);
  delete HANDLES[uid];['seg-'+uid,'h-'+uid+'-L','h-'+uid+'-R','lab-'+uid].forEach(function(id){var el=document.getElementById(id);if(el)el.remove();});var er=document.getElementById('er-'+uid);if(er&&er.parentNode)er.parentNode.remove();regionRects.forEach(function(rect){if(rect.dataset.uid===uid)rect.setAttribute('display','none');});
  savePendingDeletions();updateChangeSummary();return true;
}
function requestFeatureDeletion(uid){
  if(NEW_FEATURES[uid]){removeNewFeature(uid);return true;}
  if(PENDING_DELETIONS[uid])return true;
  if(!window.confirm('确定删除 '+uid+' 吗？写回前可在待删除行恢复；写回后仅journal/ledger保留审计记录，UID不会复用。'))return false;
  PENDING_DELETIONS[uid]={confirmed_at:new Date().toISOString()};applyFeatureDeletion(uid);showReviewStatus(uid+' 已标记待删除；请填写裁定依据并选择“确认修正”后写回。',false);return true;
}
function restoreFeatureDeletion(uid){
  var record=PENDING_DELETIONS[uid];if(!record)return false;if(record.placeholder&&record.row)record.placeholder.replaceWith(record.row);if(record.handle)HANDLES[uid]=record.handle;
  delete PENDING_DELETIONS[uid];ensureFeatureEndpointArtifacts(uid);setupEndpointEditor(uid);refreshAll();savePendingDeletions();updateChangeSummary();showReviewStatus(uid+' 已恢复，删除未写回。',false);return true;
}
function setupFeatureDeletion(){
  document.querySelectorAll('tr[data-fk]').forEach(function(row){var uid=row.dataset.fk;if(NEW_FEATURES[uid]||row.querySelector('.delete-feature'))return;var cell=row.cells&&row.cells[7];if(!cell)return;var button=document.createElement('button');button.type='button';button.className='delete-feature';button.textContent='删除行';button.style.marginLeft='5px';button.addEventListener('click',function(event){event.stopPropagation();requestFeatureDeletion(uid);});cell.appendChild(button);});
  var raw=storageGet(deletionKey());if(!raw)return;var saved;try{saved=JSON.parse(raw)||{};}catch(e){showReviewStatus('删除草稿无法解析，未恢复。',true);return;}Object.keys(saved).forEach(function(uid){if(!document.querySelector('tr[data-fk="'+uid+'"]'))return;PENDING_DELETIONS[uid]={confirmed_at:saved[uid].confirmed_at};applyFeatureDeletion(uid);});
}
function buildNewFeatureRow(uid,afterUid){
  var record=NEW_FEATURES[uid];FEATURE_TYPES[uid]=record.feature_type,row=document.createElement('tr');row.dataset.fk=uid;row.dataset.newFeature='true';bindFeatureRowSelection(row,uid);
  function cell(){var td=document.createElement('td');row.appendChild(td);return td;}
  var waveCell=cell(),wave=document.createElement('input');wave.type='number';wave.step='any';wave.className='new-feature-wave';wave.value=record.wavelength===null?'':record.wavelength;wave.setAttribute('aria-label',uid+' 新特征中心波长');wave.addEventListener('input',function(){
    // When the user specifies a center and no endpoints exist yet, extract them
    // automatically from the official curve (half-depth shoulder rule).
    var row=document.querySelector('tr[data-fk="'+uid+'"]');if(!row)return;
    var leftEl=row.querySelector('.new-feature-left'),rightEl=row.querySelector('.new-feature-right');
    var center=parseFloat(wave.value);
    if(isFinite(center)&&(!leftEl.value||!rightEl.value)){
      var ci=+row.querySelector('.new-feature-curve').value||0;
      var auto=autoExtractEndpointsForCenter(ci,center);
      if(auto){leftEl.value=auto[0];rightEl.value=auto[1];showReviewStatus(uid+' 已按官方曲线自动提取边界（半深度肩点），可拖动微调。',false);}
    }
    syncNewFeature(uid);updateChangeSummary();
  });waveCell.appendChild(wave);
  var typeCell=cell(),type=document.createElement('select');type.className='new-feature-type';[['band','band（独立带）'],['feature_region','feature_region（区域）'],['peak','peak（反射峰）']].forEach(function(pair){var option=document.createElement('option');option.value=pair[0];option.textContent=pair[1];type.appendChild(option);});type.value=record.feature_type;type.addEventListener('change',function(){syncNewFeature(uid);updateNewFeatureRole(uid);updateChangeSummary();});typeCell.appendChild(type);
  var roleCell=cell();roleCell.className='new-feature-role';
  var sentenceCell=cell();document.querySelectorAll('.sent[data-s]').forEach(function(element){var sentence={id:element.dataset.s};var label=document.createElement('label');label.className='new-feature-sentence';var input=document.createElement('input');input.type='checkbox';input.dataset.newSentence=uid;input.value=sentence.id;input.checked=(record.sentence_ids||[]).includes(sentence.id);input.addEventListener('change',function(){syncNewFeature(uid);updateChangeSummary();});label.appendChild(input);label.appendChild(document.createTextNode(sentence.id));sentenceCell.appendChild(label);});
  var semanticCell=cell(),semantic=document.createElement('span');semantic.className='semantic-text';semantic.contentEditable='plaintext-only';semantic.spellcheck=false;semantic.dataset.placeholder='填写新特征的诊断意义（必填）';semantic.textContent=record.semantic||'';semanticCell.appendChild(semantic);
  var computedCell=cell(),computed=document.createElement('span');computed.className='computed-text derived-readonly';computed.textContent='geometry_unresolved';computedCell.appendChild(computed);
  var geometryCell=cell(),geometry=document.createElement('div');geometry.className='new-feature-geometry';
  ['left','right'].forEach(function(side){var input=document.createElement('input');input.type='number';input.step='any';input.className='new-feature-'+side;input.placeholder=side==='left'?'L µm':'R µm';input.setAttribute('aria-label',uid+(side==='left'?' 左端点':' 右端点'));var value=record.interval?record.interval[side==='left'?0:1]:'';input.value=value===undefined?'':value;input.addEventListener('input',function(){syncNewFeature(uid);updateChangeSummary();});geometry.appendChild(input);});
  var curve=document.createElement('select');curve.className='new-feature-curve';curve.setAttribute('aria-label',uid+' 官方参考曲线');SPECTRA.forEach(function(c,index){if(!c.record)return;var option=document.createElement('option');option.value=String(index);option.textContent=seriesName(index);option.title=c.record;curve.appendChild(option);});curve.value=String(record.curve||0);curve.addEventListener('change',function(){var previous=HANDLES[uid],next=+curve.value,c=SPECTRA[next];if(previous&&c&&(previous.L<c.x[0]||previous.R>c.x[c.x.length-1])){curve.value=String(previous.curve);showReviewStatus(uid+' 当前端点超出所选曲线覆盖范围。',true);return;}record.curve=next;if(previous){previous.curve=next;updateSeg(uid);saveEnds();}saveNewFeatures();updateChangeSummary();});geometry.appendChild(curve);
  var autoBtn=document.createElement('button');autoBtn.type='button';autoBtn.textContent='自动边界';autoBtn.title='按官方曲线自动提取端点（极值锚定+半深度肩点）';autoBtn.setAttribute('aria-label',uid+' 自动提取边界');autoBtn.addEventListener('click',function(){
    var row=document.querySelector('tr[data-fk="'+uid+'"]');if(!row)return;
    var waveEl=row.querySelector('.new-feature-wave'),center=parseFloat(waveEl.value);
    if(!isFinite(center)){showReviewStatus(uid+' 请先给出特征中心，再自动提取边界。',true);return;}
    var ci=+row.querySelector('.new-feature-curve').value||0;
    var auto=autoExtractEndpointsForCenter(ci,center);
    if(!auto){showReviewStatus(uid+' 未能自动提取有效边界，请手动圈定端点。',true);return;}
    row.querySelector('.new-feature-left').value=auto[0];row.querySelector('.new-feature-right').value=auto[1];
    syncNewFeature(uid);if(HANDLES[uid]){HANDLES[uid].L=auto[0];HANDLES[uid].R=auto[1];updateSeg(uid);saveEnds();}
    updateChangeSummary();showReviewStatus(uid+' 已自动提取边界（半深度肩点），可拖动微调。',false);
  });geometry.appendChild(autoBtn);
  var apply=document.createElement('button');apply.type='button';apply.textContent='建立端点';apply.addEventListener('click',function(){applyNewFeatureGeometry(uid);});geometry.appendChild(apply);geometryCell.appendChild(geometry);
  var details=document.createElement('details');details.className='fingerprint-details';details.dataset.uid=uid;var summary=document.createElement('summary');summary.textContent='指纹 JSON（待建立端点）';var pre=document.createElement('pre');pre.className='fingerprint-json';pre.dataset.uid=uid;pre.textContent='{"parts":[]}';details.appendChild(summary);details.appendChild(pre);geometryCell.appendChild(details);
  BASE_FINGERPRINT_JSON[uid]='{"parts":[]}';BASE_FINGERPRINT_SUMMARY[uid]=summary.textContent;
  var statusCell=cell(),status=document.createElement('span');status.className='new-feature-status';status.textContent=record.status==='ok'?'ok | user_created（待官方复核）':'待建立指纹 | user_created';statusCell.appendChild(status);var remove=document.createElement('button');remove.type='button';remove.textContent='删除新行';remove.addEventListener('click',function(){removeNewFeature(uid);});statusCell.appendChild(remove);
  var table=document.getElementById('feature-semantic-table');if(afterUid){var after=document.querySelector('tr[data-fk="'+afterUid+'"]');if(after){after.parentNode.insertBefore(row,after.nextSibling);}}else if(table&&table.rows.length){table.rows[table.rows.length-1].after(row);}else if(table)table.appendChild(row);
  if(!row.parentNode&&table)table.appendChild(row);FEATURE_TYPES[uid]=record.feature_type;FEATURE_STATUSES[uid]=record.status||'geometry_unresolved';updateNewFeatureRole(uid);ensureTaxonomyEditor(uid);ensureAvailabilityControl(uid);return row;
}
function updateNewFeatureRole(uid){var row=document.querySelector('tr[data-fk="'+uid+'"]'),record=NEW_FEATURES[uid];if(!row||!record)return;FEATURE_TYPES[uid]=record.feature_type;FEATURE_VALUE_KINDS[uid]=record.feature_type==='band'||record.feature_type==='peak'?'discrete':'range_interval';var cell=row.querySelector('.new-feature-role');cell.textContent='';cell.appendChild(document.createTextNode(record.feature_type==='band'||record.feature_type==='peak'?'position/present':'range/present'));var small=document.createElement('small');small.textContent=record.feature_type==='band'||record.feature_type==='peak'?'discrete':'range_interval';cell.appendChild(document.createElement('br'));cell.appendChild(small);}
function insertNewFeature(afterUid){
  var uid=nextFeatureUid();NEW_FEATURES[uid]={feature_type:'band',wavelength:null,interval:null,curve:0,semantic:'',sentence_ids:[],created_at:new Date().toISOString(),status:'geometry_unresolved',attributions:[],attribution_modes:[],origin_classes:[],clark_origin_classes:[]};
  var row=buildNewFeatureRow(uid,afterUid);saveNewFeatures();setupFeatureEditing(false);setupFeatureAdjudications();updateChangeSummary();var input=row.querySelector('.new-feature-wave');if(input)input.focus();showReviewStatus(uid+' 已插入待审新行；请填写中心、语义与L/R端点，再点击“建立端点”。',false);return uid;
}
function ensureFeatureSemanticTable(){
  var table=document.getElementById('feature-semantic-table');if(table)return table;
  var heading=Array.prototype.find.call(document.querySelectorAll('h3'),function(h){return h.textContent.indexOf('特征–语义解析表')>=0;});if(!heading)return null;
  var candidate=heading.nextElementSibling;while(candidate&&candidate.tagName!=='TABLE')candidate=candidate.nextElementSibling;
  if(candidate){candidate.id='feature-semantic-table';return candidate;}return null;
}
function setupFeatureInsertion(){
  if(!ensureFeatureSemanticTable())return;
  var heading=Array.prototype.find.call(document.querySelectorAll('h3'),function(h){return h.textContent.indexOf('特征–语义解析表')>=0;});
  if(heading&&!document.getElementById('insert_feature')){
    var toolbar=document.createElement('div');toolbar.className='feature-insert-toolbar';var button=document.createElement('button');button.type='button';button.id='insert_feature';button.textContent='＋ 插入新特征';button.addEventListener('click',function(){insertNewFeature(null);});toolbar.appendChild(button);var note=document.createElement('span');note.textContent='新行默认 geometry_unresolved；填写语义并建立端点后才可导出。';toolbar.appendChild(note);heading.parentNode.insertBefore(toolbar,heading.nextSibling);
  }
  var raw=storageGet(newFeatureKey());if(!raw)return;var saved={};try{saved=JSON.parse(raw)||{};}catch(e){showReviewStatus('新特征草稿无法解析，未恢复。',true);return;}
  Object.keys(saved).forEach(function(uid){var record=saved[uid];if(!record||!record.feature_type||document.querySelector('tr[data-fk="'+uid+'"]'))return;NEW_FEATURES[uid]=record;buildNewFeatureRow(uid,null);
    if(Array.isArray(record.interval)&&record.interval.length===2){var curve=SPECTRA[record.curve];if(curve&&record.interval[0]<record.interval[1]){HANDLES[uid]={curve:record.curve,L:record.interval[0],R:record.interval[1],wl:record.wavelength===null?(record.interval[0]+record.interval[1])/2:record.wavelength,draggable:true,status:(record.status||'geometry_unresolved'),user_created:true};BASE_ENDPOINTS[uid]={L:null,R:null,curve:-1,sensor:'',record:'',measurement:''};if(typeof ENDPOINT_CAPABILITIES!=='undefined')ENDPOINT_CAPABILITIES[uid]={editable:true,reason:'provisional_geometry'};ensureFeatureEndpointArtifacts(uid);rowTypeDisabled(uid,true);}}
  });
}
function verdictPayload(){
  var note=document.getElementById('note'),noteText=note?note.value.trim():'',baseline=baselineReview(),modified=exportModifiedEndpoints(),centerEdits=centerEditValues(),newFeatures=newFeaturePayloads();
  if(!noteText){var deletionReasons=[];Object.keys(PENDING_DELETIONS).forEach(function(uid){var reason=(PENDING_DELETIONS[uid].reason||'').trim();if(reason&&!deletionReasons.includes(reason))deletionReasons.push(reason);});noteText=deletionReasons.join('；');if(noteText&&note)note.value=noteText;}
  if(!noteText&&Object.keys(centerEdits).length){noteText='人工裁定特征中心；保留before/after，并由官方曲线重算几何与指纹。';if(note)note.value=noteText;}
  return {schema_version:3,scope:'sample',sample:SAMPLE_ID,operation:Object.keys(PENDING_DELETIONS).length?'delete_features':((Object.keys(centerEdits).length||newFeatures.some(function(feature){return feature.feature_type==='band'&&adaptiveCenterEnabled(feature.uid);}))?'adaptive_center_refinement':'adjudication'),delete_features:pendingDeletionPayload(),verdict:storageGet(verdictKey())||(baseline.sample||{}).verdict||'pending',manual_adjudication:MANUAL_CORRECTED_ADJUDICATION,note:noteText,review:currentReview(noteText),baseline:{source_change_id:baseline.source_change_id||null,sample_sha256:baseline.sample_sha256||'',card_payload_sha256:baseline.card_payload_sha256||''},current_endpoints:currentEndpoints(),modified_endpoints:modified,new_features:newFeatures,manual_endpoints:modified,feature_edits:featureEditValues(),taxonomy_edits:taxonomyChanges(),structure_edits:{},center_edits:centerEdits,feature_adjudications:featureAdjudicationValues(),current_adjudications:currentAdjudications(),feature_fingerprints:featureFingerprints(),fingerprint_availability:currentFingerprintAvailability(),availability_changes:fingerprintAvailabilityChanges(),storage_available:!STORAGE_FAILED,submission_ready:true};
}
function verdictValidation(payload){
  var errors=validateNewFeatures().concat(taxonomyValidation()),verdict=payload.verdict,content=Object.keys(payload.modified_endpoints).length+Object.keys(payload.feature_edits).length+payload.new_features.length+Object.keys(payload.availability_changes).length+Object.keys(payload.taxonomy_edits).length+Object.keys(payload.structure_edits||{}).length+Object.keys(payload.center_edits||{}).length+Object.keys(payload.delete_features).length,reviews=Object.keys(payload.feature_adjudications).length;
  if(!['pending','agreed','corrected','excluded','needs_review'].includes(verdict))errors.push('未知裁定状态。');
  if(Object.keys(STALE_FEATURE_EDITS).some(function(uid){return !NEW_FEATURES[uid];}))errors.push('存在与当前卡片冲突的旧语义草稿；请逐项处理后导出。');
  var deletionUIDs=Object.keys(payload.delete_features);if(deletionUIDs.length&&!payload.note.trim())errors.push('删除特征必须填写裁定依据。');
  deletionUIDs.forEach(function(uid){if(!Number.isFinite(Date.parse(payload.delete_features[uid].confirmed_at)))errors.push(uid+' 删除缺少有效确认时间。');});
  if(content&&verdict!=='corrected')errors.push('内容修正必须使用“确认修正”。');
  if(!content&&verdict==='corrected'&&!reviews&&!(payload.manual_adjudication&&payload.manual_adjudication.explicit===true&&payload.manual_adjudication.source==='manual_mark'&&payload.manual_adjudication.verdict==='corrected'&&Number.isFinite(Date.parse(payload.manual_adjudication.adjudicated_at))))errors.push('空内容 corrected 需要本次人工点击“确认修正”。');
  if(['agreed','excluded','needs_review'].includes(verdict)&&(content||reviews))errors.push('样本级接受、剔除或待复核不能携带逐项修正；请改用确认修正或逐项裁定。');
  if(verdict==='pending'&&(content||!reviews))errors.push('pending 仅用于无内容修改的逐项裁定。');
  Object.keys(payload.feature_adjudications).forEach(function(uid){var value=payload.feature_adjudications[uid].after;if(!['pending','agreed','corrected','excluded','needs_review'].includes(value.verdict))errors.push(uid+' 裁定状态无效。');});
  Object.keys(payload.modified_endpoints).concat(Object.keys(payload.feature_edits)).concat(Object.keys(payload.taxonomy_edits)).concat(Object.keys(payload.center_edits||{})).filter(function(uid,index,array){return array.indexOf(uid)===index;}).forEach(function(uid){var current=payload.current_adjudications[uid];if(current&&['agreed','excluded','needs_review'].includes(current.verdict))errors.push(uid+(NEW_FEATURES[uid]?' 新特征的内容修正与逐项裁定冲突；请将本行裁定改为“待裁定”或“已修正”。':' 同时具有内容修正和冲突的特征裁定。'));});
  Object.keys(payload.feature_edits).forEach(function(uid){Object.keys(payload.feature_edits[uid]).forEach(function(field){var edit=payload.feature_edits[uid][field];if(field!=='semantic')errors.push('派生计算语义只允许由官方几何重算。');if(!edit.after.trim())errors.push(uid+' 专家语义不能为空。');if(edit.after.includes('[attribution:'))errors.push(uid+' 不能在叙述编辑中修改 attribution；需独立结构化裁定。');});});
  Object.keys(payload.modified_endpoints).forEach(function(uid){var type=manualFingerprintType(uid),h=HANDLES[uid];if(h&&(type==='band'||type==='peak'||type==='edge'||type==='transmission_edge'||type==='inflection')&&!(h.L<h.wl&&h.wl<h.R))errors.push(uid+' 中心必须严格位于端点内；请同时应用人工中心。');});
  Object.keys(payload.center_edits||{}).forEach(function(uid){var edit=payload.center_edits[uid],h=HANDLES[uid];if(!centerEditEligible(uid))errors.push(uid+' 仅人工裁定中心或符合条件的band CR自适应可编辑。');if(!isFinite(edit.before)||!isFinite(edit.after)||edit.before===edit.after)errors.push(uid+' 中心编辑必须包含不同的有限before/after。');if(h&&!(h.L<edit.after&&edit.after<h.R))errors.push(uid+' 裁定中心必须位于当前端点内部。');});
  return errors;
}
var DIRECT_PENDING=false,SESSION_REVIEWER=null,SESSION_REQUIRED=false,SESSION_DIALOG=null;
function directWritebackAvailable(){return location.protocol==='http:';}
function updateSessionButton(){var button=document.getElementById('session_button');if(button)button.textContent=SESSION_REVIEWER?'身份：'+SESSION_REVIEWER:'身份：选择访问码';}
function openSessionDialog(){
  if(!SESSION_DIALOG){
    SESSION_DIALOG=document.createElement('dialog');SESSION_DIALOG.className='change-preview';
    var title=document.createElement('h3');title.textContent='协同裁定身份';var label=document.createElement('label');label.textContent='个人访问码';var input=document.createElement('input');input.type='password';input.id='session_token';input.autocomplete='off';input.setAttribute('aria-label','个人访问码');
    var login=document.createElement('button');login.textContent='登录';login.addEventListener('click',loginSession);input.addEventListener('keydown',function(e){if(e.key==='Enter')loginSession(e);});
    var close=document.createElement('button');close.textContent='关闭';close.addEventListener('click',function(){SESSION_DIALOG.close();});
    var logout=document.createElement('button');logout.textContent='退出当前身份';logout.addEventListener('click',function(){fetch('/api/session/logout',{method:'POST',headers:{'X-Spectral-Writeback':'1'}}).finally(function(){SESSION_REVIEWER=null;updateSessionButton();SESSION_DIALOG.close();});});
    [title,label,input,login,logout,close].forEach(function(el){SESSION_DIALOG.appendChild(el);});document.body.appendChild(SESSION_DIALOG);
  }
  if(SESSION_DIALOG.showModal)SESSION_DIALOG.showModal();else SESSION_DIALOG.setAttribute('open','');setTimeout(function(){var input=document.getElementById('session_token');if(input)input.focus();},50);
}
function loginSession(event){
  if(event)event.preventDefault();var input=document.getElementById('session_token'),token=input?input.value:'';
  fetch('/api/session',{method:'POST',headers:{'Content-Type':'application/json','X-Spectral-Writeback':'1'},body:JSON.stringify({token:token})}).then(function(response){return response.json().then(function(data){if(!response.ok)throw new Error(data.error||'登录失败');return data;});}).then(function(data){SESSION_REVIEWER=data.reviewer;SESSION_REQUIRED=true;updateSessionButton();if(SESSION_DIALOG)SESSION_DIALOG.close();showReviewStatus('已登录：'+SESSION_REVIEWER,false);}).catch(function(error){showReviewStatus(error.message,true);});
}
function ensureSession(){if(SESSION_REVIEWER||!SESSION_REQUIRED)return Promise.resolve(true);openSessionDialog();return Promise.resolve(false);}
function setupSession(){
  if(!directWritebackAvailable())return;var actions=document.querySelector('.review-actions');
  if(actions&&!document.getElementById('session_button')){var button=document.createElement('button');button.id='session_button';button.type='button';button.addEventListener('click',openSessionDialog);actions.insertBefore(button,actions.firstChild);}
  fetch('/api/session').then(function(response){return response.json().then(function(data){SESSION_REQUIRED=!!data.required;SESSION_REVIEWER=data.reviewer||null;updateSessionButton();});}).catch(function(){updateSessionButton();});
}
function clearDraftAfterWriteback(){MANUAL_CORRECTED_ADJUDICATION=null;storageSet(endsKey(),'{}');storageSet(featureEditsKey(),'{}');storageSet(featureVerdictKey(),'{}');storageSet(newFeatureKey(),'{}');NEW_FEATURES={};storageSet(taxonomyKey(),'{}');storageSet(deletionKey(),'{}');PENDING_DELETIONS={};storageSet('v3_fingerprint_availability_'+SAMPLE_ID,'{}');storageSet(verdictKey(),'pending');storageSet(noteKey(),'');storageSet(lastExportStateKey(),'');storageSet(versionKey(),'');}
function submitDirectCorrection(){
  if(DIRECT_PENDING)return false;var payload=verdictPayload(),errors=verdictValidation(payload);if(errors.length){showReviewStatus(errors.join(' '),true);return false;}if(STORAGE_FAILED){showReviewStatus('浏览器存储不可用，未执行直接写回；请导出恢复包。',true);return false;}
  ensureSession().then(function(allowed){if(allowed)submitDirectCorrectionAuthorized(payload);});return true;
}
function submitDirectCorrectionAuthorized(payload){
  payload.submission_ready=true;var next;
  try{next=nextVersionControl(payload);}catch(e){showReviewStatus('导出失败：'+e.message,true);return;}
  var d=Object.assign({},payload,{version_control:next.value,ts:new Date().toISOString()});DIRECT_PENDING=true;
  var button=document.querySelector('.vb[data-verdict=corrected]');if(button)button.disabled=true;showReviewStatus('正在重算官方几何与指纹，并同步卡片和 sample_parse_library.json…',false);
  fetch('/api/writeback',{method:'POST',headers:{'Content-Type':'application/json','X-Spectral-Writeback':'1'},body:JSON.stringify(d)}).then(function(response){return response.json().then(function(result){if(!response.ok||!result.ok)throw new Error(result.error||'写回失败');return result;});}).then(function(result){
    commitVersionControl(next);clearDraftAfterWriteback();
    var warnings=Array.isArray(result.advisory_warnings)?result.advisory_warnings:[];
    var statusMessage='修正已写回解析卡和 sample_parse_library.json；正在刷新…';
    if(warnings.length)statusMessage='修正已写回（人工裁定优先，'+warnings.length+'条参考警告：'+warnings.join('；')+'）；正在刷新…';
    showReviewStatus(statusMessage,warnings.length>0);setTimeout(function(){location.reload();},900);
  }).catch(function(error){showReviewStatus('写回未确认：'+error.message+'。请刷新核对当前状态后再操作，勿盲目重复提交。',true);}).finally(function(){DIRECT_PENDING=false;if(button)button.disabled=false;});
}
function hasUnwrittenCardChanges(){return Object.keys(NEW_FEATURES).length>0||Object.keys(fingerprintAvailabilityChanges()).length>0||Object.keys(modifiedEndpoints()).length>0||Object.keys(featureEditValues()).length>0||Object.keys(featureAdjudicationValues()).length>0||Object.keys(taxonomyChanges()).length>0||Object.keys(PENDING_DELETIONS).length>0||storageGet(verdictKey())==='corrected';}
function allowCardNavigation(){return !hasUnwrittenCardChanges()||window.confirm('当前卡片有未写回修改。切换样本不会自动写回；各样本草稿仍保留在此浏览器。确定继续切换吗？');}
function navigateCard(file){if(!file||!allowCardNavigation())return false;location.href=encodeURIComponent(file);return true;}
function centerCurrentIndexRow(){
  var nav=document.getElementById('card_navigation'),results=document.getElementById('card_index_results');if(!nav||!results)return;var current=results.querySelector('[aria-current="page"]');if(current)results.scrollTop+=current.getBoundingClientRect().top-results.getBoundingClientRect().top-results.clientHeight/2;
}
function setupWorkspaceLayout(){
  if(document.getElementById('card_workspace'))return;var nav=document.getElementById('card_navigation');if(!nav)return;
  var workspace=document.createElement('div');workspace.id='card_workspace';workspace.className='card-workspace';var sidebar=document.createElement('aside');sidebar.className='card-index-sidebar';sidebar.setAttribute('aria-label','左侧样本索引');var main=document.createElement('main');main.id='card_document';main.className='card-document';
  document.body.insertBefore(workspace,nav);workspace.appendChild(sidebar);sidebar.appendChild(nav);
  Array.from(document.body.childNodes).forEach(function(node){if(node!==workspace)main.appendChild(node);});workspace.appendChild(main);
  var details=document.getElementById('card_index_panel');if(details)details.open=window.matchMedia('(min-width:901px)').matches;
  var style=document.createElement('style');style.textContent='.card-workspace{display:grid;grid-template-columns:300px minmax(0,1fr);gap:14px;align-items:start;margin-top:14px}.card-index-sidebar{position:sticky;top:12px;max-height:calc(100vh - 24px);overflow:auto;min-width:0}.card-index-sidebar .card-navigation{margin:0}.card-index-sidebar .card-navigation-top{align-items:stretch}.card-index-sidebar .card-navigation-top select{min-width:0;flex-basis:100%}.card-index-sidebar .card-index-controls{flex-direction:column}.card-index-sidebar .card-index-controls input,.card-index-sidebar .card-index-controls select{width:100%;max-width:none;box-sizing:border-box;flex:0 0 auto}.card-index-sidebar .card-index-results{max-height:calc(100vh - 320px)}.card-document{min-width:0}@media(max-width:900px){.card-workspace{grid-template-columns:minmax(0,1fr)}.card-index-sidebar{position:static;max-height:420px}.card-index-sidebar .card-index-results{max-height:260px}}@media print{.card-workspace{display:block}.card-index-sidebar{display:none}}';document.head.appendChild(style);centerCurrentIndexRow();
}
function setupCardNavigation(){
  if(!Array.isArray(CARD_INDEX)||!CARD_INDEX.length||document.getElementById('card_navigation'))return;
  var currentIndex=CARD_INDEX.findIndex(function(item){return item.entry===SAMPLE_ID;});if(currentIndex<0)return;
  var nav=document.createElement('nav');nav.id='card_navigation';nav.className='card-navigation';nav.setAttribute('aria-label','样本解析卡导航');
  var top=document.createElement('div');top.className='card-navigation-top';
  var indexLink=document.createElement('a');indexLink.href='index.html';indexLink.textContent='返回索引';indexLink.addEventListener('click',function(e){if(!allowCardNavigation())e.preventDefault();});top.appendChild(indexLink);
  function moveButton(label,item){var button=document.createElement('button');button.type='button';button.textContent=label;button.disabled=!item;if(item)button.addEventListener('click',function(){navigateCard(item.file);});top.appendChild(button);return button;}
  moveButton('← 上一张',CARD_INDEX[currentIndex-1]);moveButton('下一张 →',CARD_INDEX[currentIndex+1]);
  var position=document.createElement('span');position.className='card-navigation-position';position.textContent=(currentIndex+1)+' / '+CARD_INDEX.length;top.appendChild(position);
  var jump=document.createElement('select');jump.id='card_jump';jump.setAttribute('aria-label','直接跳转样本');CARD_INDEX.forEach(function(item,index){var option=document.createElement('option');option.value=item.file;option.textContent=(index+1)+'. '+item.entry;option.selected=index===currentIndex;jump.appendChild(option);});jump.addEventListener('change',function(){navigateCard(jump.value);});top.appendChild(jump);nav.appendChild(top);
  var details=document.createElement('details');details.id='card_index_panel';var summary=document.createElement('summary');summary.textContent='样本索引与筛选（'+CARD_INDEX.length+'）';details.appendChild(summary);
  var controls=document.createElement('div');controls.className='card-index-controls';var search=document.createElement('input');search.id='card_index_search';search.type='search';search.placeholder='搜索样本、类别或文件名';search.setAttribute('aria-label','搜索样本索引');controls.appendChild(search);
  var groups=Array.from(new Set(CARD_INDEX.flatMap(function(item){return item.groups||[];}))).sort();var group=document.createElement('select');group.setAttribute('aria-label','按物相组筛选');group.innerHTML='<option value="all">全部物相组</option>';groups.forEach(function(name){var option=document.createElement('option');option.value=name;option.textContent=name;group.appendChild(option);});controls.appendChild(group);
  var feature=document.createElement('select');feature.setAttribute('aria-label','按特征数筛选');feature.innerHTML='<option value="all">全部特征数</option><option value="with">有特征</option><option value="without">无特征</option>';controls.appendChild(feature);
  var risk=document.createElement('select');risk.setAttribute('aria-label','按风险筛选');risk.innerHTML='<option value="all">全部风险</option><option value="any">有风险</option><option value="none">无风险</option><option>A</option><option>B</option><option>C</option><option>D</option><option>E</option><option value="excluded">excluded</option>';controls.appendChild(risk);details.appendChild(controls);
  var reset=document.createElement('button');reset.type='button';reset.id='card_index_reset';reset.textContent='清除筛选';controls.appendChild(reset);details.appendChild(controls);
  var count=document.createElement('div');count.className='card-index-count';count.setAttribute('role','status');details.appendChild(count);var results=document.createElement('div');results.id='card_index_results';results.className='card-index-results';details.appendChild(results);nav.appendChild(details);
  var filterKey='card_index_filters_v1',saved=storageGet(filterKey);if(saved){try{var state=JSON.parse(saved);if(state&&typeof state==='object'){search.value=state.search||'';if(state.group)group.value=state.group;if(state.feature)feature.value=state.feature;if(state.risk)risk.value=state.risk;}}catch(e){storageSet(filterKey,'');}}
  function persistFilters(){storageSet(filterKey,JSON.stringify({search:search.value,group:group.value,feature:feature.value,risk:risk.value}));}
  function tokens(item){return !item.risk||item.risk==='—'?[]:item.risk.match(/excluded|[A-E]/g)||[];}
  function render(){
    var needle=search.value.trim().toLowerCase(),shown=0;results.textContent='';
    CARD_INDEX.forEach(function(item,index){var text=(item.entry+' '+(item.groups||[]).join(' ')+' '+item.file).toLowerCase(),risks=tokens(item);if(needle&&text.indexOf(needle)<0)return;if(group.value!=='all'&&(item.groups||[]).indexOf(group.value)<0)return;if(feature.value==='with'&&item.features===0||feature.value==='without'&&item.features!==0)return;if(risk.value==='any'&&!risks.length||risk.value==='none'&&risks.length||!['all','any','none'].includes(risk.value)&&risks.indexOf(risk.value)<0)return;
      var button=document.createElement('button');button.type='button';button.className='card-index-row'+(index===currentIndex?' current':'');button.dataset.file=item.file;button.disabled=index===currentIndex;if(index===currentIndex)button.setAttribute('aria-current','page');var title=document.createElement('span');title.textContent=(index+1)+'. '+item.entry;var meta=document.createElement('small');meta.textContent=(item.groups||[]).join('；')+' | 特征 '+item.features+(risks.length?' | '+risks.join(','):'');button.appendChild(title);button.appendChild(meta);button.addEventListener('click',function(){navigateCard(item.file);});results.appendChild(button);shown++;
    });if(!shown){var empty=document.createElement('div');empty.className='card-index-empty';var message=document.createElement('span');message.textContent='没有匹配的样本。';var action=document.createElement('button');action.type='button';action.textContent='清除筛选并显示全部';action.addEventListener('click',function(){reset.click();});empty.appendChild(message);empty.appendChild(action);results.appendChild(empty);}count.textContent='显示 '+shown+' / '+CARD_INDEX.length+' 张';
  }
  [search,group,feature,risk].forEach(function(el){el.addEventListener('input',function(){persistFilters();render();});el.addEventListener('change',function(){persistFilters();render();});});reset.addEventListener('click',function(){search.value='';group.value='all';feature.value='all';risk.value='all';persistFilters();render();search.focus();});details.addEventListener('toggle',function(){if(details.open)setTimeout(function(){search.focus();},0);});details.addEventListener('keydown',function(e){if(e.key==='Escape'){details.open=false;summary.focus();}});render();
  document.addEventListener('keydown',function(e){var typing=/INPUT|TEXTAREA|SELECT/.test(document.activeElement&&document.activeElement.tagName);if(e.altKey&&(e.key==='ArrowLeft'||e.key==='ArrowRight')){var next=CARD_INDEX[currentIndex+(e.key==='ArrowLeft'?-1:1)];if(next){e.preventDefault();navigateCard(next.file);}}else if(e.key==='/'&&!typing){e.preventDefault();details.open=true;search.focus();search.select();}});
  var anchor=document.querySelector('body>h2+div');if(anchor)anchor.parentNode.insertBefore(nav,anchor.nextSibling);else document.body.insertBefore(nav,document.body.firstChild);
  var style=document.createElement('style');style.textContent='.card-navigation{margin:10px 0 0;padding:10px 12px;background:var(--canvas,#fff);border:1px solid var(--hairline,#e5e3df);border-radius:12px}.card-navigation-top{display:flex;gap:7px;align-items:center;flex-wrap:wrap}.card-navigation-position{color:var(--slate,#5d5b54);font-size:12px}.card-navigation-top select{min-width:220px;max-width:100%;flex:1 1 260px}.card-navigation a{color:var(--link,#0075de)}.card-navigation details{margin-top:8px}.card-navigation summary{cursor:pointer;font-weight:600}.card-index-controls{display:flex;gap:6px;flex-wrap:wrap;margin:8px 0}.card-index-controls input{flex:1 1 220px;min-height:30px}.card-index-controls select{max-width:210px;min-height:30px}.card-index-count{font-size:12px;color:var(--slate,#5d5b54);margin:4px 0}.card-index-results{display:grid;gap:4px;max-height:320px;overflow:auto;padding-right:3px}.card-index-row{display:flex;flex-direction:column;align-items:flex-start;text-align:left;padding:6px 9px;border:1px solid var(--hairline,#e5e3df);border-radius:8px;background:var(--canvas,#fff)}.card-index-row small{color:var(--slate,#5d5b54)}.card-index-row.current{background:var(--tint-lavender,#e6e0f5);border-left:3px solid var(--primary,#5645d4);opacity:1}.card-index-row:not(.current):hover{background:var(--surface-soft,#fafaf9)}@media(max-width:700px){.card-navigation-top select{flex-basis:100%}.card-index-controls select{max-width:100%;flex:1 1 140px}}';document.head.appendChild(style);setupWorkspaceLayout();
}
function setupModernLayout(){
  if(!document.querySelector('meta[name="viewport"]')){var meta=document.createElement('meta');meta.name='viewport';meta.content='width=device-width,initial-scale=1';document.head.appendChild(meta);}
  document.querySelectorAll('table').forEach(function(table){if(table.parentNode.classList&&table.parentNode.classList.contains('table-scroll'))return;var wrap=document.createElement('div');wrap.className='table-scroll';wrap.tabIndex=0;wrap.setAttribute('role','region');wrap.setAttribute('aria-label','特征语义表，可横向滚动');table.parentNode.insertBefore(wrap,table);wrap.appendChild(table);});
  var actions=document.querySelector('.vb')?document.querySelector('.vb').parentNode:null;if(actions)actions.classList.add('review-actions');
  if(specEl){specEl.setAttribute('width','100%');specEl.removeAttribute('height');}
  var style=document.createElement('style');style.id='modern-card-layout';style.textContent=':root{--canvas:#ffffff;--surface:#f6f5f4;--surface-soft:#fafaf9;--tint-gray:#f0eeec;--hairline:#e5e3df;--hairline-soft:#ede9e4;--hairline-strong:#c8c4be;--ink:#1a1a1a;--charcoal:#37352f;--slate:#5d5b54;--steel:#787671;--primary:#5645d4;--primary-pressed:#4534b3;--link:#0075de;--success:#157f2e;--warning:#b34a00;--error:#e03131;--hl:#fef7d6;--tint-lavender:#e6e0f5}body{max-width:1440px;margin:0 auto!important;padding:18px!important;background:var(--surface);color:var(--ink);font-family:Inter,system-ui,-apple-system,"Segoe UI","Noto Sans CJK SC",sans-serif!important;font-size:13px;line-height:1.55}.card-document>h2{font-size:22px;font-weight:600;line-height:1.3;letter-spacing:-.2px;margin:0;padding:16px 18px;background:var(--canvas);border:1px solid var(--hairline);border-radius:12px 12px 0 0}.card-document>h2+div{padding:10px 18px;background:var(--canvas);border:1px solid var(--hairline);border-top:0;border-radius:0 0 12px 12px;color:var(--slate)}h3{font-size:16px;font-weight:600;margin:24px 0 8px}hr{border:0;border-top:1px solid var(--hairline);margin:24px 0}a{color:var(--link)}button{min-height:32px;padding:4px 12px;border:1px solid var(--hairline-strong);border-radius:8px;background:var(--canvas);color:var(--ink);cursor:pointer;font-size:12.5px}button:hover{background:var(--tint-gray)}button:disabled{cursor:not-allowed;opacity:.5}button:focus-visible,a:focus-visible,select:focus-visible,input:focus-visible,[contenteditable]:focus-visible,summary:focus-visible{outline:2px solid var(--primary);outline-offset:1px}.chart-toolbar{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin:8px 0}.chart-toolbar button{min-width:36px}#spec{display:block;width:100%;max-width:960px;height:auto;border:1px solid var(--hairline)!important;border-radius:8px;background:var(--canvas)}.sent{padding:9px 12px;margin:6px 0;background:var(--canvas);border:1px solid var(--hairline-soft);border-left:3px solid var(--hairline-strong);border-radius:8px;line-height:1.55}.sent:hover{background:var(--surface-soft)}.sent.hl{background:var(--hl)}.sent.riskA{border-left-color:var(--error)}.sent.riskD{border-left-color:#7b3ff2}.table-scroll{max-width:100%;overflow:auto;border:1px solid var(--hairline);border-radius:8px;background:var(--canvas)}.table-scroll table{border-collapse:separate;border-spacing:0;min-width:980px}.table-scroll th{position:sticky;top:0;z-index:2;background:var(--surface);font-weight:600;color:var(--charcoal)}.table-scroll th,.table-scroll td{padding:8px 10px;border:0;border-right:1px solid var(--hairline-soft);border-bottom:1px solid var(--hairline-soft);vertical-align:top;line-height:1.55}.table-scroll tr:last-child td{border-bottom:0}.table-scroll td:nth-child(5){min-width:310px}.table-scroll td:nth-child(6){min-width:260px}.table-scroll td:nth-child(7){min-width:220px}.table-scroll tr[data-fk].hl{background:var(--hl)}.badge{border-radius:9999px;padding:1px 8px;background:var(--tint-gray);color:var(--charcoal)}.fingerprint-json{max-width:520px;max-height:220px;border-radius:6px;font-family:"JetBrains Mono",ui-monospace,Menlo,monospace;font-size:11px}.review-actions{position:sticky;bottom:0;z-index:10;display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:16px;padding:12px!important;background:var(--canvas);border:1px solid var(--hairline);border-radius:12px;box-shadow:0 2px 8px rgba(0,0,0,.06)}.review-actions .vb[data-verdict=corrected]{background:var(--primary);border-color:var(--primary);color:#fff;font-weight:600}.review-actions .vb[data-verdict=corrected]:hover{background:var(--primary-pressed)}.review-status{padding:6px 10px;border-radius:8px;background:var(--tint-gray)}.review-status.warn{background:var(--hl)}.endpoint-editor{margin-top:4px}.endpoint-input{min-height:28px;border:1px solid var(--hairline-strong);border-radius:6px;background:var(--canvas)}.series-legend{padding:5px 0;color:var(--slate)}.change-summary{border-radius:8px}td[data-field=status_risks]{white-space:nowrap}td[data-status=ok]{color:var(--success);font-weight:500}td[data-status=geometry_unresolved]{color:var(--warning);font-weight:500}td[data-status=excluded_sample]{color:var(--error)}td[data-status=no_spectrum_coverage]{color:var(--steel)}@media(max-width:700px){body{padding:8px!important}.card-document>h2{font-size:17px;padding:12px}.card-document>h2+div{padding:10px 12px}.table-scroll table{min-width:900px}.review-actions{padding:9px!important}.review-actions button{flex:1 1 auto}.endpoint-editor{margin-left:0}}@media print{body{max-width:none;background:#fff;padding:0!important}.review-actions,.chart-toolbar,button{display:none!important}.table-scroll{overflow:visible}.table-scroll table{min-width:0;font-size:10px}#spec{max-width:100%}}';document.head.appendChild(style);
  document.querySelectorAll('td[data-field="status_risks"]').forEach(function(td){var t=td.textContent||'';var s=t.indexOf('geometry_unresolved')>=0?'geometry_unresolved':t.indexOf('excluded_sample')>=0?'excluded_sample':t.indexOf('no_spectrum_coverage')>=0?'no_spectrum_coverage':/^\s*ok\b/.test(t)?'ok':'';if(s)td.dataset.status=s;});
  enhanceEvidenceRows();

  var baseline=document.createElement('style');baseline.textContent='.card-document,.card-navigation{font-variant-numeric:tabular-nums}.card-document>h2{text-wrap:balance}.sent,.table-scroll td,.card-index-row{text-wrap:pretty}.card-index-empty{display:flex;flex-direction:column;gap:8px;padding:12px;border:1px dashed #c3c2b7;border-radius:6px;color:#52514e}.card-index-empty button{align-self:flex-start}.review-actions{bottom:env(safe-area-inset-bottom);padding-bottom:max(12px,env(safe-area-inset-bottom))!important}@media(max-width:900px){.card-index-sidebar{top:max(12px,env(safe-area-inset-top))}}';document.head.appendChild(baseline);
}

function enhanceEvidenceRows(){
  var evStyle=document.createElement('style');evStyle.textContent='.evidence-block{font-size:10.5px;color:var(--steel,#787671);margin-top:5px;line-height:1.55;border-top:1px dashed var(--hairline-soft,#ede9e4);padding-top:4px}.evidence-block .ev-warn{color:var(--warning,#b34a00);font-weight:500}.tone-badge{background:var(--tint-lavender,#e6e0f5)}';document.head.appendChild(evStyle);
  if(typeof HANDLES==='undefined'||typeof SPECTRA==='undefined')return;
  function crMin(curve,L,R){
    var x=curve.x,y=curve.y,n=x.length,iL=-1,iR=-1,i;
    for(i=0;i<n;i++){if(iL<0&&x[i]>=L)iL=i;if(x[i]<=R)iR=i;}
    if(iL<0||iR<0||iR-iL<2)return null;
    var yl=y[iL],yr=y[iR],span=x[iR]-x[iL];if(!span)return null;
    var best=1e9,bi=-1,raw=1e9,ri2=-1;
    for(i=iL;i<=iR;i++){
      var c=yl+(yr-yl)*(x[i]-x[iL])/span,cr=c?y[i]/c:1e9;
      if(cr<best){best=cr;bi=i;}
      if(y[i]<raw){raw=y[i];ri2=i;}
    }
    if(bi<0)return null;
    return {pos:x[bi],depth:1-best,rawPos:x[ri2],rawAtEnd:ri2===iL||ri2===iR,crAtEnd:bi===iL||bi===iR};
  }
  function crPeak(curve,L,R){
    var x=curve.x,y=curve.y,n=x.length,iL=-1,iR=-1,i;
    for(i=0;i<n;i++){if(iL<0&&x[i]>=L)iL=i;if(x[i]<=R)iR=i;}
    if(iL<0||iR<0||iR-iL<2)return null;
    var yl=y[iL],yr=y[iR],span=x[iR]-x[iL];if(!span)return null;
    var best=-1e9,bi=-1,raw=-1e9,ri2=-1;
    for(i=iL;i<=iR;i++){
      var c=yl+(yr-yl)*(x[i]-x[iL])/span,cr=c?y[i]/c:1e9;
      if(cr>best){best=cr;bi=i;}
      if(y[i]>raw){raw=y[i];ri2=i;}
    }
    if(bi<0)return null;
    return {pos:x[bi],prominence:best-1,rawPos:x[ri2],rawAtEnd:ri2===iL||ri2===iR,crAtEnd:bi===iL||bi===iR};
  }
  function mechHint(w,semText){
    if(/goethite|hematite/i.test(semText)&&w>=0.4&&w<=1.2)return 'Fe³⁺ 电子跃迁/晶体场（候选）';
    if(/jarosite|alunite/i.test(semText)&&w>=2.1&&w<=2.35)return 'SO₄/OH/Fe–OH 组合带区（非唯一候选）';
    if(w>=0.4&&w<=0.7)return 'Fe 电子跃迁/电荷转移区（候选）';
    if(w>=0.85&&w<=1.2)return 'Fe 电子跃迁区（候选；价态未定）';
    if(w>=1.3&&w<=1.5)return 'OH/水 泛频区（候选）';
    if(w>=1.6&&w<=1.8)return '电子跃迁/有机倍频区（候选）';
    if(w>=1.85&&w<=2.05)return '水吸收区（候选）';
    if(w>=2.05&&w<=2.25)return 'Al-OH 粘土/云母区（候选）';
    if(w>2.25&&w<=2.32)return 'CO₃/Al–OH/Fe–OH/SO₄ 组合带区（候选，非唯一）';
    if(w>2.32&&w<=2.45)return 'Mg-OH/CO3 区（候选）';
    return '';
  }
  document.querySelectorAll('tr[data-fk]').forEach(function(row){
    var uid=row.dataset.fk,h=HANDLES[uid];
    if(!h||h.curve==null||row.dataset.evidenceEnhanced)return;
    var curve=SPECTRA[h.curve];if(!curve||!curve.x)return;
    var kind=((row.querySelector('td[data-field="feature_type"]')||{}).textContent||'').trim();
    var semText=(row.querySelector('.semantic-text')||{}).textContent||'';
    var badges=row.querySelector('.semantic-badges');
    var tone='';
    if(/no evidence|not evident|no .*absorption/i.test(semText))tone='否定陈述';
    else if(/could|possibly|possibility|may |might|uncertain/i.test(semText))tone='或然';
    else if(/suggest/i.test(semText))tone='提示';
    if(tone&&badges){var b=document.createElement('span');b.className='badge tone-badge';b.textContent=tone;b.title='专家语气强度（自动识别，供参考）';badges.appendChild(b);}
    var geoCell=row.querySelector('td[data-field="geometry"]')||row.cells[6];
    if(!geoCell)return;
    row.dataset.evidenceEnhanced='1';
    var block=document.createElement('div');block.className='evidence-block';
    var lines=[];
    if(kind==='edge'||kind==='transmission_edge'||kind==='inflection'){
      lines.push('边/拐点观测：CR depth 不适用；以审核后的 edge_transition 向量为准');
      if(h.status==='geometry_unresolved')lines.push('geometry_unresolved：仅保留描述性解释，不恢复指纹');
      block.innerHTML=lines.join('<br>');geoCell.appendChild(block);return;
    }
    if(/Fe2\+/i.test(semText))lines.push('来源归属含 Fe²⁺：候选 H，非实测 Fe 价态');
    if(kind==='peak'){
      var p=crPeak(curve,h.L,h.R);if(!p)return;
      var peakText='实时线性端点 CR prominence='+p.prominence.toFixed(3)+'｜raw 峰位 '+p.rawPos.toFixed(4)+' µm｜CR 峰位 '+p.pos.toFixed(4)+' µm';
      if(p.crAtEnd)peakText+='｜CR 峰在端点（需复核）';
      lines.push(peakText);
      lines.push('峰特征：不使用吸收带 CR depth，不以极小值描述峰');
      block.innerHTML=lines.join('<br>');geoCell.appendChild(block);return;
    }
    var g=crMin(curve,h.L,h.R);if(!g)return;
    var wlCell=row.querySelector('td[data-field="wavelength"]');
    if(wlCell&&typeof h.wl==='number'){
      var delta=g.pos-h.wl;
      if(Math.abs(delta)>0.005){
        var d=document.createElement('div');d.className='evidence-block';
        d.textContent='实测 '+g.pos.toFixed(4)+' µm（Δ'+(delta>=0?'+':'')+delta.toFixed(3)+'）';
        wlCell.appendChild(d);
      }
    }
    var ev='实时线性端点 CR depth='+g.depth.toFixed(3);
    if(g.rawAtEnd)ev+='｜raw 极小在端点（肩特征）';
    else if(Math.abs(g.rawPos-g.pos)>0.005)ev+='｜raw≠CR（连续统斜率影响）';
    else ev+='｜raw=CR';
    if(g.crAtEnd)ev+='｜CR 极小在端点（未 bracket）';
    lines.push(ev);
    var positions=[],used=0;
    SPECTRA.forEach(function(c2,ci){
      if(!c2||!c2.x||ci===h.curve)return;
      if(c2.x[0]>h.L||c2.x[c2.x.length-1]<h.R)return;
      var g2=crMin(c2,h.L,h.R);
      if(g2&&g2.depth>0.002){positions.push(g2.pos);used++;}
    });
    if(positions.length){
      positions.push(g.pos);
      var lo=Math.min.apply(null,positions),hi=Math.max.apply(null,positions);
      var cc='跨曲线带位 '+lo.toFixed(3)+'–'+hi.toFixed(3)+' µm（'+(used+1)+' 条）';
      if(hi-lo>0.02)cc+=' <span class="ev-warn">粒度/配置敏感</span>';
      else cc+='（一致）';
      lines.push(cc);
    }
    var hint=mechHint(g.pos,semText);if(hint)lines.push('谱区提示（非特征级机理裁定）：'+hint);
    block.innerHTML=lines.join('<br>');
    geoCell.appendChild(block);
  });
}

function setupDirectWorkbench(){
  setupModernLayout();
  var note=document.getElementById('note');if(!note)return;note.style.display='none';note.value='';
  document.querySelectorAll('.vb').forEach(function(button){if(button.dataset.verdict==='corrected'){button.textContent='✎ 确认修正并写回';button.title='自动重算几何与指纹，并同步解析卡和 sample_parse_library.json';}else button.style.display='none';});
  var current=document.getElementById('vd');if(current&&current.parentNode)current.parentNode.style.display='none';
  document.querySelectorAll('button').forEach(function(button){if(button.textContent==='保存备注')button.textContent='保存草稿';if(button.textContent==='导出裁定 JSON')button.textContent='导出备份';});
  if(!document.getElementById('change_summary')){var summary=document.createElement('div');summary.id='change_summary';summary.className='change-summary';note.parentNode.insertBefore(summary,note);}
  if(!document.getElementById('change_preview')){var dialog=document.createElement('dialog');dialog.id='change_preview';dialog.className='change-preview';var pre=document.createElement('pre');pre.id='change_preview_text';var close=document.createElement('button');close.textContent='关闭';close.addEventListener('click',function(){dialog.close();});dialog.appendChild(pre);dialog.appendChild(close);document.body.appendChild(dialog);}
  var buttons=document.querySelector('.vb')?document.querySelector('.vb').parentNode:null;if(buttons&&!document.getElementById('direct_preview')){var preview=document.createElement('button');preview.id='direct_preview';preview.textContent='预览差异';preview.addEventListener('click',previewChanges);buttons.appendChild(preview);}
  var style=document.createElement('style');style.textContent='.change-summary{margin:6px 0;padding:6px 8px;background:#f4f4f1;border-left:3px solid #898781}.change-summary[data-changed=true]{border-left-color:#b26a00;background:#fff8e1}.change-preview{width:min(760px,90vw)}.change-preview pre{white-space:pre-wrap}.derived-readonly{opacity:.88}';document.head.appendChild(style);updateChangeSummary();setupSession();
  showReviewStatus(directWritebackAvailable()?'本地写回模式：确认修正后直接同步卡片和主 JSON。':'草稿模式：通过本地写回服务打开卡片后可一键写回。',false);centerCurrentIndexRow();
}
function exportVerdict(){
  try{
    save();var payload=verdictPayload(),errors=verdictValidation(payload);if(errors.length){showReviewStatus(errors.join(' '),true);return false;}
    var probe=new Blob(['{}'],{type:'application/json'}),probeUrl=URL.createObjectURL(probe);URL.revokeObjectURL(probeUrl);
    var next=nextVersionControl(payload);if(next.isNew&&!commitVersionControl(next))payload.storage_available=false;
    payload.submission_ready=payload.storage_available;
    var d=Object.assign({},payload,{version_control:next.value,ts:new Date().toISOString()});
    var b=new Blob([JSON.stringify(d,null,2)],{type:'application/json'}),a=document.createElement('a'),url=URL.createObjectURL(b);
    a.href=url;a.download=(SAMPLE_ID.replace(/[<>:"/\\|?*\x00-\x1F]/g,'_').trim()||'sample').slice(0,80)+'_verdict.json';a.rel='noopener';document.body.appendChild(a);a.click();a.remove();setTimeout(function(){URL.revokeObjectURL(url);},1000);
    showReviewStatus(payload.storage_available?'已导出 schema-3 专家裁定包；请离线 dry-run 并审查差异后写回。':'已导出恢复包，但浏览器存储不可用；该包不能正式写回。',!payload.storage_available);return true;
  }catch(e){showReviewStatus('导出失败：'+(e&&e.message?e.message:e),true);return false;}
}
function updateFeatureEmphasis(){
  var compact=specEl&&specEl.clientWidth<560;
  document.querySelectorAll('tr[data-fk]').forEach(function(row){var on=row.dataset.fk===ACTIVE_FEATURE;row.classList.toggle('hl',on);row.setAttribute('aria-selected',on?'true':'false');});
  Object.keys(HANDLES).forEach(function(uid){
    if(!fingerprintAvailability(uid)){setFingerprintVisibility(uid,false);return;}
    var active=ACTIVE_FEATURE===uid,dim=ACTIVE_FEATURE&& !active;
    ['L','R'].forEach(function(side){var el=document.getElementById('h-'+uid+'-'+side);if(!el)return;el.style.opacity=dim?'0.16':'0.96';el.setAttribute('stroke',el.getAttribute('aria-disabled')==='true'?'#898781':featureColor(uid));el.setAttribute('stroke-width',active?'3':'2');});
    var seg=document.getElementById('seg-'+uid);if(seg){seg.style.opacity=dim?'0.12':'0.95';seg.setAttribute('stroke',featureColor(uid));seg.setAttribute('stroke-width',active?'2.4':'1.2');}
    var lab=document.getElementById('lab-'+uid);if(lab){lab.style.opacity=dim?'0.12':'1';lab.setAttribute('font-weight',active?'600':'400');if(compact&&!active)lab.setAttribute('display','none');else lab.removeAttribute('display');}
  });
}
function bindFeatureRowSelection(row,uid){
  if(!row||row.dataset.selectionBound==='true')return;
  row.dataset.selectionBound='true';row.onclick=null;row.tabIndex=0;row.setAttribute('aria-selected','false');
  row.addEventListener('click',function(event){if(event.target.closest('button,input,select,textarea,a,summary'))return;hlFeat(uid);});
  row.addEventListener('keydown',function(event){if(event.key==='Enter'||event.key===' '){event.preventDefault();hlFeat(uid);}});
}
function setActiveFeature(uid){ACTIVE_FEATURE=uid;updateFeatureEmphasis();updateReferenceToolbar();}
function hlFeat(k){ACTIVE_FEATURE=ACTIVE_FEATURE===k?null:k;updateFeatureEmphasis();updateReferenceToolbar();}
function hlSent(s){document.querySelectorAll('[data-s]').forEach(function(r){r.classList.toggle('hl',r.dataset.s===s);});}
function setHover(x,y){HOVER_X=Math.max(XV[0],Math.min(XV[1],x));HOVER_Y=y;renderHover();}
function hideHover(){HOVER_X=null;if(hoverlineEl)hoverlineEl.setAttribute('display','none');if(tipEl)tipEl.style.display='none';}
function onHoverMove(e){
  if(DRAG||PAN){hideHover();return;}
  var r=specEl.getBoundingClientRect(),px=(e.clientX-r.left)*(W/r.width),py=(e.clientY-r.top)*(H/r.height);
  if(px<ML||px>W-MR||py<MT||py>H-MB){hideHover();return;}
  setHover(dataX(px),e.clientY);
}
function onSpecKey(e){
  if(e.key==='Escape'){hideHover();e.preventDefault();return;}
  if(e.key==='+'||e.key==='='){zoomBy(0.8);e.preventDefault();return;}
  if(e.key==='-'){zoomBy(1.25);e.preventDefault();return;}
  if(e.key==='0'){resetView();e.preventDefault();return;}
  if(e.key!=='ArrowLeft'&&e.key!=='ArrowRight')return;
  var step=(XV[1]-XV[0])/100,x=HOVER_X===null?(XV[0]+XV[1])/2:HOVER_X;
  x+=e.key==='ArrowLeft'?-step:step;
  var r=specEl.getBoundingClientRect();setHover(x,r.top+48);e.preventDefault();
}
function handleKeydown(uid,side,e){
  if(!endpointCapability(uid).editable)return;
  if(e.key!=='ArrowLeft'&&e.key!=='ArrowRight')return;
  e.preventDefault();e.stopPropagation();
  var h=HANDLES[uid],c=SPECTRA[h.curve],dir=e.key==='ArrowLeft'?-1:1,step=e.shiftKey?10:1;
  var idx=nearestIdx(c.x,h[side])+dir*step;idx=Math.max(0,Math.min(c.x.length-1,idx));var w=c.x[idx];
  if(side==='L'){var ri=nearestIdx(c.x,h.R);idx=Math.min(idx,Math.max(0,ri-1));w=c.x[idx];}
  else{var li=nearestIdx(c.x,h.L);idx=Math.max(idx,Math.min(c.x.length-1,li+1));w=c.x[idx];}
  if(w===h[side])return;h[side]=w;DERIVED_SEMANTIC_DIRTY[uid]=true;syncNewFeatureFromHandle(uid);updateSeg(uid);adaptStatedCenterToCR(uid);saveEnds();updateChangeSummary();
}
function buildLegend(){
  if(SPECTRA.length<2||!specEl||document.getElementById('series_legend'))return;
  var legend=document.createElement('div');legend.id='series_legend';legend.className='series-legend';legend.setAttribute('aria-label','光谱序列图例');
  SPECTRA.forEach(function(c,i){
    var item=document.createElement('span');item.className='series-item';
    var swatch=document.createElement('span');swatch.className='series-swatch';swatch.style.borderTopColor=seriesColor(i);swatch.style.borderTopStyle=seriesDash(i)?'dashed':'solid';
    var name=document.createElement('span');name.textContent=seriesName(i);
    item.appendChild(swatch);item.appendChild(name);legend.appendChild(item);
  });
  specEl.parentNode.insertBefore(legend,specEl);
}
function buildReferenceToolbar(){
  if(SPECTRA.length<2||document.getElementById('reference-curve-toolbar'))return;
  var reset=document.querySelector('button[onclick="resetView()"]'),bar=reset&&reset.parentNode;if(!bar)return;
  var uid=Object.keys(HANDLES).find(function(uid){return referenceCurveCapability(uid).editable;});if(!uid)return;
  var label=document.createElement('label');label.id='reference-curve-toolbar';label.className='reference-toolbar';label.textContent='指纹来源 ';
  var select=document.createElement('select');select.id='reference-curve-main';select.dataset.uid=uid;select.setAttribute('aria-label','选择当前特征的指纹提取来源');select.title='选择当前特征的指纹提取来源；切换后重算 CR 和指纹，写回时更新官方 record/sensor';
  SPECTRA.forEach(function(c,i){if(!c.record)return;var option=document.createElement('option');option.value=String(i);option.textContent=seriesName(i);option.title=c.record;select.appendChild(option);});
  select.value=String(HANDLES[uid].curve);select.addEventListener('change',function(){var target=ACTIVE_FEATURE&&referenceCurveCapability(ACTIVE_FEATURE).editable?ACTIVE_FEATURE:select.dataset.uid;selectReferenceCurve(target,select.value);var per=document.getElementById('reference-'+target);if(per)per.value=String(HANDLES[target].curve);});
  label.appendChild(select);bar.insertBefore(label,bar.firstChild);
}
function updateReferenceToolbar(){
  var select=document.getElementById('reference-curve-main');if(!select)return;
  var uid=ACTIVE_FEATURE&&referenceCurveCapability(ACTIVE_FEATURE).editable?ACTIVE_FEATURE:select.dataset.uid;
  if(!uid||!HANDLES[uid])return;select.dataset.uid=uid;select.value=String(HANDLES[uid].curve);
}
function buildChartToolbar(){
  var reset=document.querySelector('button[onclick="resetView()"]');if(!reset||!reset.parentNode)return;var bar=reset.parentNode;bar.classList.add('chart-toolbar');reset.textContent='适应全图';reset.setAttribute('aria-label','适应完整光谱范围');
  if(document.getElementById('zoom_out'))return;
  var out=document.createElement('button');out.id='zoom_out';out.type='button';out.textContent='−';out.title='缩小波长范围';out.setAttribute('aria-label','缩小');out.addEventListener('click',function(){zoomBy(1.25);});bar.insertBefore(out,reset);
  var inside=document.createElement('button');inside.id='zoom_in';inside.type='button';inside.textContent='+';inside.title='放大波长范围';inside.setAttribute('aria-label','放大');inside.addEventListener('click',function(){zoomBy(0.8);});bar.insertBefore(inside,reset);
  var clear=document.createElement('button');clear.type='button';clear.textContent='清除高亮';clear.addEventListener('click',function(){setActiveFeature(null);});bar.appendChild(clear);buildReferenceToolbar();
}
function setupChart(){
  specEl=document.getElementById('spec');if(!specEl)return;
  try{ADAPTIVE_CENTER=JSON.parse(storageGet(adaptiveCenterKey())||'{}')||{};}catch(e){ADAPTIVE_CENTER={};showReviewStatus('中心自适应偏好无法解析，使用默认设置。',true);}
  document.querySelectorAll('tr[data-fk]').forEach(function(row){var uid=row.dataset.fk,kind=row.cells&&row.cells.length>2?row.cells[2].querySelector('small'):null;FEATURE_TYPES[uid]=row.cells&&row.cells.length>1?row.cells[1].textContent.trim():'';FEATURE_VALUE_KINDS[uid]=kind?kind.textContent.trim():'';PROMINENCE_FEATURES[uid]=/reflectance peak|prominence=/i.test(row.textContent);bindFeatureRowSelection(row,uid);});
  ensureFeatureRegionHandles();ensurePeakHandles();ensureEdgeHandles();ensureOtherIntervalHandles();
  Object.keys(MANUAL_FINGERPRINT_ADJUDICATION).forEach(function(uid){if(MANUAL_FINGERPRINT_ADJUDICATION[uid]!==true||!supportsManualFingerprint(uid))return;if(!HANDLES[uid])initialFeatureEndpoints(uid);if(HANDLES[uid]){HANDLES[uid].draggable=true;if(typeof ENDPOINT_CAPABILITIES!=='undefined')ENDPOINT_CAPABILITIES[uid]={editable:true,reason:'human_fingerprint_adjudication'};}});
  Object.keys(HANDLES).forEach(function(uid){var h=HANDLES[uid],c=SPECTRA[h.curve]||{};if(!isFinite(BASE_CENTERS[uid]))BASE_CENTERS[uid]=h.wl;if((!h.user_created||!NEW_FEATURES[uid])&&!(h.manual_adjudication_created&&h.manual_initial))BASE_ENDPOINTS[uid]={L:h.L,R:h.R,curve:h.curve,sensor:c.sensor||'',record:c.record||'',measurement:c.measurement||''};else if(!BASE_ENDPOINTS[uid])BASE_ENDPOINTS[uid]={L:null,R:null,curve:-1,sensor:'',record:'',measurement:''};});
  specEl.setAttribute('role','img');specEl.setAttribute('aria-label','光谱曲线和可调整吸收带端点');specEl.setAttribute('tabindex','0');
  var defs=mk('defs',{}),clip=mk('clipPath',{id:'plotClip'});clip.appendChild(mk('rect',{x:ML,y:MT,width:W-ML-MR,height:H-MT-MB}));defs.appendChild(clip);specEl.insertBefore(defs,specEl.firstChild);
  var overlay=mk('g',{id:'plot_overlay','clip-path':'url(#plotClip)'}),before=null;
  Array.prototype.slice.call(specEl.children).forEach(function(el){
    var id=el.id||'';
    if(/^h-|^seg-|^lab-/.test(id))overlay.appendChild(el);
    else if(!before&&el.tagName&&el.tagName.toLowerCase()==='rect'&&el.getAttribute('fill')==='none')before=el;
  });
  specEl.insertBefore(overlay,before);
  hoverlineEl=mk('line',{id:'hoverline',x1:0,x2:0,y1:MT,y2:H-MB,stroke:'#52514e','stroke-width':1,display:'none','pointer-events':'none'});overlay.appendChild(hoverlineEl);
  regionRects=Array.prototype.slice.call(specEl.querySelectorAll('rect')).filter(function(r){if(r.hasAttribute('data-start'))return true;var fill=r.getAttribute('fill');return !!fill&&fill!=='none'&&!r.getAttribute('stroke')&&(+r.getAttribute('y'))===MT;});
  regionRects.forEach(function(r){
    var x=+r.getAttribute('x'),w=+r.getAttribute('width');
    if(!r.dataset.start)r.dataset.start=dataX(x);
    if(!r.dataset.end)r.dataset.end=dataX(x+w);
    r.setAttribute('clip-path','url(#plotClip)');
  });
  if(typeof FEATURE_INTERVALS!=='undefined'){
    regionRects.forEach(function(r){r.remove();});
    regionRects=Object.keys(FEATURE_INTERVALS).filter(function(uid){return !HANDLES[uid];}).map(function(uid){
      var interval=FEATURE_INTERVALS[uid],rect=mk('rect',{x:pxData(interval[0]),y:MT,width:Math.max(0,pxData(interval[1])-pxData(interval[0])),height:H-MT-MB,fill:'#1f77b4',opacity:0.10});
      rect.dataset.start=interval[0];rect.dataset.end=interval[1];rect.dataset.uid=uid;rect.setAttribute('clip-path','url(#plotClip)');specEl.insertBefore(rect,overlay);return rect;
    });
  }
  Object.keys(HANDLES).forEach(function(uid){
    var h=HANDLES[uid],disabled=!endpointCapability(uid).editable;
    ['L','R'].forEach(function(side){
      var el=document.getElementById('h-'+uid+'-'+side),c=SPECTRA[h.curve];if(!el||!c)return;
      el.setAttribute('r',disabled?'4':'6');el.setAttribute('stroke',disabled?'#898781':'#0b0b0b');el.setAttribute('fill',disabled?'#f9f9f7':'#fff');el.setAttribute('opacity',disabled?'0.45':'0.95');el.style.cursor=disabled?'not-allowed':'ew-resize';
      el.setAttribute('tabindex','0');el.setAttribute('role','slider');el.setAttribute('aria-label',uid+(side==='L'?' 左端点':' 右端点')+(disabled?'（固定）':''));el.setAttribute('aria-disabled',disabled?'true':'false');el.setAttribute('aria-valuemin',c.x[0]);el.setAttribute('aria-valuemax',c.x[c.x.length-1]);
      if(disabled)el.setAttribute('title','该特征端点固定，不可拖动');
      else el.addEventListener('keydown',function(e){handleKeydown(uid,side,e);});
    });
    var seg=document.getElementById('seg-'+uid),lab=document.getElementById('lab-'+uid);
    if(seg)seg.setAttribute('stroke',disabled?'#898781':'#0b0b0b');if(lab)lab.setAttribute('fill',disabled?'#52514e':'#0b0b0b');
    setupEndpointEditor(uid);
  });
  tipEl=document.createElement('div');tipEl.id='spectip';tipEl.className='spectip';tipEl.setAttribute('role','tooltip');tipEl.style.display='none';document.body.appendChild(tipEl);
  buildLegend();
  buildChartToolbar();
}
window.addEventListener('DOMContentLoaded',function(){
  loadManualFingerprintAdjudication();cacheFeatureFingerprints();setupFeatureInsertion();setupTaxonomyEditing();setupFeatureDeletion();setupChart();
  setupFeatureEditing();
  setupFingerprintAvailability();
  setupCardNavigation();
  setupDirectWorkbench();
  if(specEl){
    specEl.addEventListener('wheel',onWheel,{passive:false});
    specEl.addEventListener('dblclick',function(e){e.preventDefault();resetView();});
    specEl.addEventListener('pointermove',onHoverMove);
    specEl.addEventListener('pointerleave',hideHover);
    specEl.addEventListener('focus',function(){var r=specEl.getBoundingClientRect();setHover((XV[0]+XV[1])/2,r.top+48);});
    specEl.addEventListener('keydown',onSpecKey);
  }
  loadEnds();loadCenterEdits();loadReview();refreshAll();centerCurrentIndexRow();
  window.addEventListener('resize',requestRefresh);
  /* Reveal only after the workbench is fully initialized; cards start with
     body{visibility:hidden} and a 4s inline fallback timer covers JS errors. */
  document.body.style.visibility='visible';document.body.setAttribute('data-wb-ready','1');
});
