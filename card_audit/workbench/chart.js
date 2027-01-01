function ensureEndpointEditorStyle(){
  if(document.getElementById('endpoint-editor-style'))return;
  var style=document.createElement('style');style.id='endpoint-editor-style';style.textContent='.endpoint-editor{display:inline-flex;gap:3px;align-items:center;margin-left:8px;flex-wrap:wrap}.endpoint-input{width:78px;font-size:11px;padding:1px 3px}.endpoint-apply,.endpoint-reset{font-size:11px;padding:1px 5px}.reference-editor{display:inline-flex;margin-left:8px}.reference-select{max-width:180px;font-size:11px;min-height:28px}.reference-toolbar{display:inline-flex;align-items:center;gap:4px;font-size:11px;white-space:nowrap}.reference-toolbar select{max-width:220px;min-height:30px}';document.head.appendChild(style);
}
function applyEndpointEdit(uid){
  var capability=endpointCapability(uid);if(!capability.editable){showReviewStatus(uid+' 不可编辑：'+capability.reason,true);return false;}
  var h=HANDLES[uid],c=SPECTRA[h.curve],l=+document.getElementById('edit-'+uid+'-L').value,r=+document.getElementById('edit-'+uid+'-R').value;
  if(!isFinite(l)||!isFinite(r)||l>=r||l<c.x[0]||r>c.x[c.x.length-1]||nearestIdx(c.x,l)>=nearestIdx(c.x,r)){showReviewStatus(uid+' 端点无效：需 L<R、位于光谱范围内且采样索引有序。',true);return false;}
  h.L=l;h.R=r;DERIVED_SEMANTIC_DIRTY[uid]=true;syncNewFeatureFromHandle(uid);updateSeg(uid);adaptStatedCenterToCR(uid);var ok=saveEnds();updateChangeSummary();if(ok)showReviewStatus(uid+' 已应用人工端点并同步指纹；CR中心按开关自适应，请选择“确认修正”并填写裁定依据。',false);return ok;
}
function applyManualCenterEdit(uid){
  if(!manualFingerprintUnlocked(uid)){showReviewStatus(uid+' 请先解锁人工指纹裁定。',true);return false;}
  var h=HANDLES[uid],input=document.getElementById('manual-center-'+uid),value=input?+input.value:NaN;
  if(!h||!isFinite(value)||!(h.L<value&&value<h.R)){showReviewStatus(uid+' 人工中心必须严格位于当前左右端点内部。',true);return false;}
  var before=isFinite(BASE_CENTERS[uid])?BASE_CENTERS[uid]:h.wl;
  if(before===value)delete CENTER_EDITS[uid];else CENTER_EDITS[uid]={before:before,after:value};
  h.wl=value;saveCenterEdits();updateStatedCenterDisplay(uid);updateSeg(uid);updateChangeSummary();showReviewStatus(uid+' 已应用人工中心；默认不自动改写，band如需CR自适应请另行勾选。',false);return true;
}
function resetEndpointEdit(uid){
  var b=BASE_ENDPOINTS[uid];if(!b)return false;
  if(HANDLES[uid]&&HANDLES[uid].user_created&&NEW_FEATURES[uid]){
    var record=NEW_FEATURES[uid];if(!record||!record.interval)return false;
    HANDLES[uid].L=record.interval[0];HANDLES[uid].R=record.interval[1];HANDLES[uid].curve=record.curve;DERIVED_SEMANTIC_DIRTY[uid]=true;syncNewFeatureFromHandle(uid);updateSeg(uid);var ok=saveEnds();updateChangeSummary();if(ok)showReviewStatus(uid+' 已恢复本次新建端点。',false);return ok;
  }
  if(HANDLES[uid]&&HANDLES[uid].manual_adjudication_created&&(b.L===null||b.L===undefined)){
    var initial=HANDLES[uid].manual_initial;if(!initial)return false;
    HANDLES[uid].L=initial.L;HANDLES[uid].R=initial.R;HANDLES[uid].curve=initial.curve;HANDLES[uid].wl=initial.wl;DERIVED_SEMANTIC_DIRTY[uid]=true;updateSeg(uid);var restored=saveEnds();updateChangeSummary();if(restored)showReviewStatus(uid+' 已恢复本次人工建立的初始候选区间；原特征仍无可写回端点。',false);return restored;
  }
  HANDLES[uid].L=b.L;HANDLES[uid].R=b.R;HANDLES[uid].curve=b.curve;if(isFinite(BASE_CENTERS[uid])){HANDLES[uid].wl=BASE_CENTERS[uid];delete CENTER_EDITS[uid];saveCenterEdits();updateStatedCenterDisplay(uid);}DERIVED_SEMANTIC_DIRTY[uid]=true;updateSeg(uid);var select=document.getElementById('reference-'+uid);if(select)select.value=String(b.curve);var ok=saveEnds();updateChangeSummary();updateReferenceToolbar();if(ok)showReviewStatus(uid+' 已恢复初始参考光谱与端点。',false);return ok;
}
function selectReferenceCurve(uid,value){
  if(!referenceCurveCapability(uid).editable){showReviewStatus(uid+' 当前特征不允许切换参考光谱。',true);return false;}
  var h=HANDLES[uid],index=+value,c=SPECTRA[index],select=document.getElementById('reference-'+uid);
  if(!c||!c.record){showReviewStatus(uid+' 所选曲线缺少已验证的官方记录，不能作为写回参考。',true);if(select)select.value=String(h.curve);updateReferenceToolbar();return false;}
  if(h.L<c.x[0]||h.R>c.x[c.x.length-1]||nearestIdx(c.x,h.L)>=nearestIdx(c.x,h.R)){showReviewStatus(uid+' 当前端点超出 '+seriesName(index)+' 的覆盖范围；请保留原参考或先调整端点。',true);if(select)select.value=String(h.curve);updateReferenceToolbar();return false;}
  DERIVED_SEMANTIC_DIRTY[uid]=true;h.curve=index;syncNewFeatureFromHandle(uid);updateSeg(uid);adaptStatedCenterToCR(uid);var ok=saveEnds();updateChangeSummary();updateReferenceToolbar();if(ok)showReviewStatus(uid+' 已切换至 '+seriesName(index)+'；CR 与指纹已按新参考重算，中心按开关自适应，确认后由服务端读取官方记录复核。',false);return ok;
}
function setupReferenceSelector(uid){
  var er=document.getElementById('er-'+uid);if(!er||er.parentNode.querySelector('.reference-editor')||!referenceCurveCapability(uid).editable)return;
  var options=SPECTRA.map(function(c,i){return {curve:c,index:i};}).filter(function(item){return !!item.curve.record;});if(!options.length)return;
  var wrap=document.createElement('label');wrap.className='reference-editor';wrap.textContent='指纹来源 ';var select=document.createElement('select');select.id='reference-'+uid;select.className='reference-select';select.setAttribute('aria-label',uid+' 指纹提取参考光谱');
  options.forEach(function(item){var option=document.createElement('option');option.value=String(item.index);option.textContent=seriesName(item.index);option.title=item.curve.record;select.appendChild(option);});
  select.value=String(HANDLES[uid].curve);select.addEventListener('change',function(){selectReferenceCurve(uid,select.value);});wrap.appendChild(select);er.parentNode.appendChild(wrap);
}
function setupEndpointEditor(uid){
  ensureEndpointEditorStyle();var er=document.getElementById('er-'+uid);if(!er||er.parentNode.querySelector('.endpoint-editor'))return;
  var wrap=document.createElement('span');wrap.className='endpoint-editor';wrap.dataset.endpointEditor=uid;
  ['L','R'].forEach(function(side){var input=document.createElement('input');input.className='endpoint-input';input.id='edit-'+uid+'-'+side;input.type='number';input.step='any';input.setAttribute('aria-label',uid+(side==='L'?' 左端点':' 右端点'));input.value=HANDLES[uid][side];input.disabled=!endpointCapability(uid).editable;wrap.appendChild(input);});
  var apply=document.createElement('button');apply.type='button';apply.className='endpoint-apply';apply.textContent='应用端点';apply.disabled=!endpointCapability(uid).editable;apply.addEventListener('click',function(){applyEndpointEdit(uid);});wrap.appendChild(apply);
  var reset=document.createElement('button');reset.type='button';reset.className='endpoint-reset';reset.textContent='恢复初始';reset.disabled=!endpointCapability(uid).editable;reset.addEventListener('click',function(){resetEndpointEdit(uid);});wrap.appendChild(reset);
  var manual=document.createElement('button');manual.type='button';manual.className='manual-fingerprint';manual.textContent=manualFingerprintUnlocked(uid)?'人工裁定已解锁':'人工裁定指纹';manual.title='显式解锁人工端点/谷心裁定；只修改本特征，确认修正后才写回';manual.disabled=manualFingerprintUnlocked(uid);manual.addEventListener('click',function(){unlockManualFingerprint(uid);});wrap.appendChild(manual);
  if(manualFingerprintUnlocked(uid)&&manualCenterEligible(uid)){
    var centerText={band:'人工谷心 ',peak:'人工峰位 ',edge:'人工边中心 ',transmission_edge:'人工边中心 ',inflection:'人工拐点 '}[(FEATURE_TYPES[uid]||'').toLowerCase()]||'人工中心 ';
    var centerLabel=document.createElement('label');centerLabel.className='manual-center-label';centerLabel.textContent=centerText;
    var center=document.createElement('input');center.id='manual-center-'+uid;center.className='endpoint-input';center.type='number';center.step='any';center.value=HANDLES[uid].wl;center.setAttribute('aria-label',uid+' '+centerText.trim());centerLabel.appendChild(center);wrap.appendChild(centerLabel);
    var centerApply=document.createElement('button');centerApply.type='button';centerApply.textContent='应用谷心';centerApply.addEventListener('click',function(){applyManualCenterEdit(uid);});wrap.appendChild(centerApply);
    var note=document.createElement('small');note.textContent=HANDLES[uid].status==='excluded_sample'?'参考样本：状态不变':'人工模式：默认不自动改谷心';wrap.appendChild(note);
  }
  if(!endpointCapability(uid).editable){var reason=document.createElement('span');reason.className='endpoint-lock-reason';reason.textContent=endpointCapability(uid).reason;wrap.appendChild(reason);}er.parentNode.appendChild(wrap);setupReferenceSelector(uid);ensureAdaptiveCenterControl(uid);
}
function versionKey(){return 'version_control_'+SAMPLE_ID;}
function versionState(payload){var copy=JSON.parse(JSON.stringify(payload));if(copy.review)delete copy.review.reviewed_at;delete copy.ts;return JSON.stringify(copy);}
function baselineVersionAnchor(baseline){
  var revision=Number.isInteger(baseline.source_export_revision)?baseline.source_export_revision:0,changeId=baseline.source_change_id||null;
  return {format:1,revision:revision,previous_revision:Math.max(0,revision-1),previous_change_id:changeId,history:revision>0?[{change_id:changeId,revision:revision}]:[]};
}
function nextVersionControl(payload){
  var baseline=baselineReview(),baselineRevision=Number.isInteger(baseline.source_export_revision)?baseline.source_export_revision:0;
  var prior=baselineVersionAnchor(baseline),raw=storageGet(versionKey());if(raw){try{prior=JSON.parse(raw);}catch(e){throw new Error('旧版本历史无法解析，已停止导出。');}}
  if(!prior||prior.format!==1||!Number.isInteger(prior.revision)||!Array.isArray(prior.history))throw new Error('旧版本历史结构无效，已停止导出。');
  var lastPrior=prior.history.length?prior.history[prior.history.length-1]:null;
  if(prior.revision<baselineRevision||(baselineRevision>0&&prior.revision===baselineRevision&&baseline.source_change_id&&(!lastPrior||lastPrior.change_id!==baseline.source_change_id)))prior=baselineVersionAnchor(baseline);
  if(prior.revision>0&&(!prior.history.length||prior.history[prior.history.length-1].revision!==prior.revision))throw new Error('旧版本历史头部不一致，已停止导出。');
  var state=versionState(payload),lastState=storageGet(lastExportStateKey());
  if(lastState===state&&prior.revision>0&&prior.history.length)return {value:prior,state:state,isNew:false};
  if(prior.revision>baselineRevision)throw new Error('浏览器版本历史高于当前生产基线，请刷新并重新裁定。');
  var previousRevision=prior.revision,revision=previousRevision+1,previousChangeId=prior.history.length?prior.history[prior.history.length-1].change_id:null;
  var token=window.crypto&&crypto.randomUUID?crypto.randomUUID().slice(0,8):Date.now().toString(36)+Math.random().toString(36).slice(2,6);
  var entry={change_id:'r'+revision+'-'+token,revision:revision,previous_revision:previousRevision,previous_change_id:previousChangeId,ts:new Date().toISOString(),verdict:payload.verdict,note:payload.note,reviewer:payload.review.reviewer,changes:{endpoints:Object.keys(payload.modified_endpoints),new_features:payload.new_features.map(function(feature){return feature.uid;}),availability_changes:Object.keys(payload.availability_changes),feature_edits:Object.keys(payload.feature_edits),fingerprints:Object.keys(payload.feature_fingerprints),feature_adjudications:Object.keys(payload.feature_adjudications),taxonomy_edits:Object.keys(payload.taxonomy_edits),structure_edits:Object.keys(payload.structure_edits||{}),center_edits:Object.keys(payload.center_edits||{}),delete_features:Object.keys(payload.delete_features)}};
  var history=prior.history.concat([entry]);
  var value={format:1,revision:revision,previous_revision:previousRevision,previous_change_id:previousChangeId,history:history};return {value:value,state:state,isNew:true};
}
function commitVersionControl(next){var ok=storageSet(versionKey(),JSON.stringify(next.value));ok=storageSet(lastExportStateKey(),next.state)&&ok;return ok;}
function endpointDetails(u){
  var h=HANDLES[u],c=SPECTRA[h.curve]||{};
  var value={L:h.L,R:h.R,curve:h.curve,sensor:c.sensor||'',record:c.record||'',measurement:c.measurement||'',meta_html:c.meta_html||'',status:h.status||'',draggable:h.draggable===true,provisional:h.status==='geometry_unresolved'};
  if((FEATURE_TYPES[u]||'').toLowerCase()==='band'&&(NEW_FEATURES[u]||h.user_created===true||manualFingerprintUnlocked(u)))value.center_adaptive=adaptiveCenterEnabled(u);
  return value;
}
function currentEndpoints(){var m={};Object.keys(HANDLES).forEach(function(u){m[u]=endpointDetails(u);});return m;}
function modifiedEndpoints(){
  var m={};Object.keys(HANDLES).forEach(function(u){
    var h=HANDLES[u],b=BASE_ENDPOINTS[u],c=SPECTRA[h.curve]||{};
    if(!b||Math.abs(h.L-b.L)>1e-9||Math.abs(h.R-b.R)>1e-9||h.curve!==b.curve||(c.record||'')!==(b.record||'')){m[u]=endpointDetails(u);m[u].before={L:b.L,R:b.R,curve:b.curve,sensor:b.sensor||'',record:b.record||'',measurement:b.measurement||''};}
  });return m;
}
function exportModifiedEndpoints(){
  var m=modifiedEndpoints(),centerEdits=centerEditValues();
  Object.keys(centerEdits).forEach(function(uid){
    if(m[uid]||!HANDLES[uid])return;
    var h=HANDLES[uid],b=BASE_ENDPOINTS[uid]||{},c=SPECTRA[h.curve]||{};
    if(b.L===null||b.L===undefined)return;
    m[uid]={L:h.L,R:h.R,curve:h.curve,sensor:c.sensor||'',record:c.record||'',measurement:c.measurement||'',meta_html:c.meta_html||'',status:h.status||'',draggable:h.draggable===true,provisional:h.status==='geometry_unresolved',before:{L:b.L,R:b.R,curve:b.curve,sensor:b.sensor||'',record:b.record||'',measurement:b.measurement||''}};
  });
  return m;
}
function intervalFingerprint(uid){
  var h=HANDLES[uid],c=SPECTRA[h.curve],x=c.x,y=c.y;
  var li=nearestIdx(x,h.L),ri=nearestIdx(x,h.R);if(li>ri){var t=li;li=ri;ri=t;}
  var base=JSON.parse(BASE_FINGERPRINT_JSON[uid]||'{"parts":[]}'),role=base.parts.length===1&&base.parts[0].role==='composite'?'composite':'interval';
  var points=[];for(var i=li;i<=ri;i++)points.push([x[i],y[i]]);
  return {role:role,source_uid:null,curve:h.curve,sensor:c.sensor||'',endpoint_source:'handle',left:h.L,right:h.R,index_start:li,index_end:ri,point_count:points.length,points:points};
}
function currentRatioParts(ratioUid){
  var base=JSON.parse(BASE_FINGERPRINT_JSON[ratioUid]||'{"parts":[]}'),parts=base.parts||[];
  if(!parts.length&&base.disabled_from)parts=base.disabled_from.parts||[];
  return parts.map(function(part){
    if(!part.source_uid||!HANDLES[part.source_uid])return part;
    var current=intervalFingerprint(part.source_uid);current.role=part.role;current.source_uid=part.source_uid;return current;
  });
}
function updateRatioFingerprints(componentUid){
  (RATIO_DEPENDENTS[componentUid]||[]).forEach(function(ratioUid){
    var row=document.querySelector('tr[data-fk="'+ratioUid+'"]'),details=row?row.querySelector('.fingerprint-details'):null;if(!details)return;
    var pre=details.querySelector('.fingerprint-json'),summary=details.querySelector('summary'),modified=JSON.parse(BASE_FINGERPRINT_JSON[ratioUid]).parts.some(function(part){return part.source_uid&&modifiedEndpoints()[part.source_uid];});
    if(modified){
      var parts=currentRatioParts(ratioUid),count=parts.reduce(function(n,p){return n+p.point_count;},0);
      pre.textContent=JSON.stringify({status:'recorded',reason:null,modified:true,parts:parts});summary.textContent='指纹 JSON（'+count+' 点，已修改）';details.dataset.modified='true';
    }else{
      pre.textContent=BASE_FINGERPRINT_JSON[ratioUid];summary.textContent=BASE_FINGERPRINT_SUMMARY[ratioUid];delete details.dataset.modified;
    }
  });
}
function featureFingerprints(){
  var out={},modified=exportModifiedEndpoints();
  Object.keys(modified).forEach(function(uid){if(HANDLES[uid])out[uid]={status:'recorded',reason:null,parts:[intervalFingerprint(uid)]};});
  Object.keys(modified).forEach(function(uid){
    (RATIO_DEPENDENTS[uid]||[]).forEach(function(ratioUid){out[ratioUid]={status:'recorded',reason:null,modified:true,parts:currentRatioParts(ratioUid)};});
  });
  Object.keys(modified).forEach(function(uid){if(!fingerprintAvailability(uid))out[uid]={status:'unavailable',reason:'disabled_by_user',parts:[]};});
  Object.keys(NEW_FEATURES).forEach(function(uid){if(!fingerprintAvailability(uid))out[uid]={status:'unavailable',reason:'disabled_by_user',parts:[]};});
  Object.keys(fingerprintAvailabilityChanges()).forEach(function(uid){
    var enabled=fingerprintAvailability(uid),type=(FEATURE_TYPES[uid]||'').toLowerCase();
    if(enabled&&HANDLES[uid]&&supportsManualFingerprint(uid))out[uid]={status:'recorded',reason:null,parts:[intervalFingerprint(uid)]};
    if(!enabled)out[uid]={status:'unavailable',reason:'disabled_by_user',parts:[]};
    (RATIO_DEPENDENTS[uid]||[]).forEach(function(ratioUid){out[ratioUid]=fingerprintAvailability(ratioUid)?{status:'recorded',reason:null,parts:currentRatioParts(ratioUid)}:{status:'unavailable',reason:'disabled_by_user',parts:[]};});
  });
  return out;
}
function updateFingerprintJSON(uid){
  var row=document.querySelector('tr[data-fk="'+uid+'"]'),details=row?row.querySelector('.fingerprint-details'):null;
  if(!details)return;
  var pre=details.querySelector('.fingerprint-json'),summary=details.querySelector('summary'),modified=!!modifiedEndpoints()[uid];
  if(!fingerprintAvailability(uid)){
    var change=fingerprintAvailabilityChanges()[uid],userDisabled=(change&&change.before===true&&change.after===false)||modifiedEndpoints()[uid]||NEW_FEATURES[uid];
    if(userDisabled||!BASE_FINGERPRINT_JSON[uid]){
      pre.textContent=JSON.stringify({status:'unavailable',reason:'disabled_by_user',parts:[]});summary.textContent='指纹不可用（用户关闭）';details.dataset.modified='true';
    }else{
      pre.textContent=BASE_FINGERPRINT_JSON[uid];summary.textContent=BASE_FINGERPRINT_SUMMARY[uid];delete details.dataset.modified;
    }
    return;
  }
  if(modified){
    var part=intervalFingerprint(uid);pre.textContent=JSON.stringify({status:'recorded',reason:null,modified:true,parts:[part]});
    summary.textContent='指纹 JSON（'+part.point_count+' 点，已修改）';details.dataset.modified='true';
  }else if(Object.prototype.hasOwnProperty.call(BASE_FINGERPRINT_JSON,uid)){
    pre.textContent=BASE_FINGERPRINT_JSON[uid];summary.textContent=BASE_FINGERPRINT_SUMMARY[uid];delete details.dataset.modified;
  }
}
function featureEditsKey(){return 'v3_feature_edits_'+SAMPLE_ID;}
function featureFieldElement(uid,field){
  var row=document.querySelector('tr[data-fk="'+uid+'"]');if(!row)return null;
  return row.querySelector(field==='semantic'?'.semantic-text':'.computed-text');
}
function currentFeatureField(uid,field){
  var el=featureFieldElement(uid,field);return el?el.textContent:null;
}
function setFeatureField(uid,field,value){
  var el=featureFieldElement(uid,field);if(!el)return false;
  el.textContent=value;return true;
}
function featureEditValues(){
  var out=JSON.parse(JSON.stringify(STALE_FEATURE_EDITS));Object.keys(NEW_FEATURES).forEach(function(uid){delete out[uid];});
  Object.keys(BASE_FEATURE_TEXT).forEach(function(uid){
    if(NEW_FEATURES[uid])return;
    ['semantic','computed_semantic'].forEach(function(field){
      var before=BASE_FEATURE_TEXT[uid][field],after=currentFeatureField(uid,field);
      if(after!==null&&after!==before){if(!out[uid])out[uid]={};out[uid][field]={before:before,after:after};}
    });
  });
  return out;
}
function saveFeatureEdits(){return storageSet(featureEditsKey(),JSON.stringify(featureEditValues()));}
function refreshFeatureDirty(){
  Object.keys(BASE_FEATURE_TEXT).forEach(function(uid){
    ['semantic','computed_semantic'].forEach(function(field){
      var el=featureFieldElement(uid,field);if(el)el.classList.toggle('feature-edit-dirty',currentFeatureField(uid,field)!==BASE_FEATURE_TEXT[uid][field]);
    });
  });
}
function loadFeatureEdits(){
  var raw=storageGet(featureEditsKey());if(!raw)return;
  var edits,stale=0,invalid=0;
  try{edits=JSON.parse(raw);}catch(e){showReviewStatus('旧语义编辑无法解析，已使用当前卡片文本。',true);return;}
  if(!edits||typeof edits!=='object'||Array.isArray(edits)){showReviewStatus('旧语义编辑格式无效，已使用当前卡片文本。',true);return;}
  Object.keys(edits).forEach(function(uid){
    if(!BASE_FEATURE_TEXT[uid]||!edits[uid]||typeof edits[uid]!=='object'){invalid++;return;}
    Object.keys(edits[uid]).forEach(function(field){
      if(field!=='semantic'&&field!=='computed_semantic'){invalid++;return;}
      var edit=edits[uid][field],base=BASE_FEATURE_TEXT[uid][field];
      if(!edit||typeof edit.before!=='string'||typeof edit.after!=='string'){invalid++;return;}
      if(NEW_FEATURES[uid]){
        if(field==='semantic'){var semantic=edit.after.trim();setFeatureField(uid,field,semantic);NEW_FEATURES[uid].semantic=semantic;BASE_FEATURE_TEXT[uid][field]=semantic;saveNewFeatures();}
        return;
      }
      if(edit.before===base){if(edit.after!==base)setFeatureField(uid,field,edit.after);}
      else if(edit.after===base){/* already incorporated by an offline import: prune */}
      else{stale++;if(!STALE_FEATURE_EDITS[uid])STALE_FEATURE_EDITS[uid]={};STALE_FEATURE_EDITS[uid][field]={before:edit.before,after:edit.after};}
    });
  });
  if(stale)showReviewStatus('有 '+stale+' 条旧语义编辑与当前卡片版本不一致，已保留在导出中但未应用。',true);
  else if(invalid)showReviewStatus('有 '+invalid+' 条旧语义编辑格式无效，已忽略。',true);
  saveFeatureEdits();refreshFeatureDirty();
}
function resetFeatureEdits(){
  Object.keys(BASE_FEATURE_TEXT).forEach(function(uid){
    if(NEW_FEATURES[uid])return;
    ['semantic','computed_semantic'].forEach(function(field){setFeatureField(uid,field,BASE_FEATURE_TEXT[uid][field]);});
  });
  STALE_FEATURE_EDITS={};var ok=storageSet(featureEditsKey(),'{}');refreshFeatureDirty();updateChangeSummary();if(ok)showReviewStatus('已恢复当前卡片的初始语义文本。',false);return ok;
}
function baseFeatureAdjudication(uid){
  var features=baselineReview().features||{},value=features[uid]||{};
  return {verdict:value.verdict||'pending',rationale:value.rationale||value.note||''};
}
function currentFeatureAdjudication(uid){
  var select=document.getElementById('fv-'+uid),note=document.getElementById('fn-'+uid),base=baseFeatureAdjudication(uid);
  return {verdict:select?select.value:base.verdict,rationale:note?note.value.trim():base.rationale};
}
function currentAdjudications(){var out={};document.querySelectorAll('tr[data-fk]').forEach(function(row){out[row.dataset.fk]=currentFeatureAdjudication(row.dataset.fk);});return out;}
function featureAdjudicationValues(){
  var out={};document.querySelectorAll('tr[data-fk]').forEach(function(row){var uid=row.dataset.fk,b=baseFeatureAdjudication(uid),a=currentFeatureAdjudication(uid);if(a.verdict!==b.verdict||a.rationale!==b.rationale)out[uid]={before:b,after:a};});return out;
}
function saveFeatureAdjudications(){return storageSet(featureVerdictKey(),JSON.stringify(featureAdjudicationValues()));}
function loadFeatureAdjudications(){
  var raw=storageGet(featureVerdictKey());if(!raw)return;var edits,stale=0;
  try{edits=JSON.parse(raw);}catch(e){showReviewStatus('旧特征裁定无法解析，已使用当前卡片基线。',true);return;}
  Object.keys(edits||{}).forEach(function(uid){var select=document.getElementById('fv-'+uid),note=document.getElementById('fn-'+uid),edit=edits[uid];if(!select||!edit||!edit.before||!edit.after)return;var base=baseFeatureAdjudication(uid);if(edit.before.verdict!==base.verdict||edit.before.rationale!==base.rationale){stale++;return;}select.value=edit.after.verdict;note.value=edit.after.rationale||'';});
  if(stale)showReviewStatus('有 '+stale+' 条特征裁定基于旧版本，未应用；请重新复核。',true);
}
function resetFeatureAdjudications(){document.querySelectorAll('tr[data-fk]').forEach(function(row){var base=baseFeatureAdjudication(row.dataset.fk),select=document.getElementById('fv-'+row.dataset.fk),note=document.getElementById('fn-'+row.dataset.fk);if(select)select.value=base.verdict;if(note)note.value=base.rationale;});var ok=saveFeatureAdjudications();updateChangeSummary();if(ok)showReviewStatus('已恢复特征裁定基线。',false);return ok;}
function setupFeatureAdjudications(){
  document.querySelectorAll('tr[data-fk]').forEach(function(row){
    var uid=row.dataset.fk,cell=row.cells&&row.cells[row.cells.length-1];if(!cell||cell.querySelector('.feature-adjudication'))return;
    var wrap=document.createElement('span');wrap.className='feature-adjudication';wrap.dataset.featureReview=uid;
    var select=document.createElement('select');select.id='fv-'+uid;select.setAttribute('aria-label',uid+' 专家裁定');
    [['pending','待裁定'],['agreed','接受'],['corrected','已修正'],['excluded','剔除（保留记录）'],['needs_review','待复核']].forEach(function(pair){var option=document.createElement('option');option.value=pair[0];option.textContent=pair[1];if(NEW_FEATURES[uid]&&['agreed','excluded','needs_review'].includes(pair[0]))option.disabled=true;select.appendChild(option);});
    var base=baseFeatureAdjudication(uid);select.value=base.verdict;
    var note=document.createElement('input');note.id='fn-'+uid;note.className='feature-review-note';note.type='text';note.placeholder='该特征依据（可沿用总依据）';note.setAttribute('aria-label',uid+' 裁定依据');note.value=base.rationale;
    select.addEventListener('change',function(){saveFeatureAdjudications();updateChangeSummary();});note.addEventListener('input',function(){saveFeatureAdjudications();updateChangeSummary();});
    wrap.appendChild(select);wrap.appendChild(note);cell.appendChild(wrap);
  });
  loadFeatureAdjudications();
}
function updateChangeSummary(){
  var el=document.getElementById('change_summary');if(!el)return;
  var endpoints=modifiedEndpoints(),edits=featureEditValues(),reviews=featureAdjudicationValues(),taxonomy=taxonomyChanges(),deletions=pendingDeletionPayload(),verdict=storageGet(verdictKey())||(baselineReview().sample||{}).verdict||'pending';
  el.textContent='裁定 '+verdict+'｜端点 '+Object.keys(endpoints).length+'｜中心 '+Object.keys(centerEditValues()).length+'｜专家语义 '+Object.keys(edits).length+'｜分类 '+Object.keys(taxonomy).length+'｜删除 '+Object.keys(deletions).length+'｜特征裁定 '+Object.keys(reviews).length+'｜新特征 '+Object.keys(NEW_FEATURES).length+'｜指纹开关 '+Object.keys(fingerprintAvailabilityChanges()).length+'｜ratio 联动 '+Math.max(0,Object.keys(featureFingerprints()).length-Object.keys(endpoints).length);
  el.dataset.changed=(Object.keys(endpoints).length+Object.keys(centerEditValues()).length+Object.keys(edits).length+Object.keys(reviews).length+Object.keys(taxonomy).length+Object.keys(deletions).length+Object.keys(NEW_FEATURES).length+Object.keys(fingerprintAvailabilityChanges()).length)>0?'true':'false';
}
function changePreviewText(){
  var lines=['样本：'+SAMPLE_ID,'裁定：'+(storageGet(verdictKey())||(baselineReview().sample||{}).verdict||'pending'),''];
  var endpoints=modifiedEndpoints();Object.keys(endpoints).forEach(function(uid){var e=endpoints[uid];lines.push(uid+' 端点：'+e.before.L+'–'+e.before.R+' → '+e.L+'–'+e.R+' µm');});
  var centers=centerEditValues();Object.keys(centers).forEach(function(uid){lines.push(uid+' stated feature center：'+centers[uid].before+' → '+centers[uid].after+' µm（人工裁定；官方曲线写回复核）');});
  var edits=featureEditValues();Object.keys(edits).forEach(function(uid){Object.keys(edits[uid]).forEach(function(field){lines.push(uid+' '+field+'：','- '+edits[uid][field].before,'+ '+edits[uid][field].after);});});
  Object.keys(PENDING_DELETIONS).forEach(function(uid){lines.push(uid+' 删除该行：仅活跃特征移除，journal/ledger保留审计记录，UID不复用。'+(PENDING_DELETIONS[uid].reason?'｜理由：'+PENDING_DELETIONS[uid].reason:''));});
  var taxonomy=taxonomyChanges();Object.keys(taxonomy).forEach(function(uid){var change=taxonomy[uid];lines.push(uid+' 分类：','- '+JSON.stringify(change.before),'+ '+JSON.stringify(change.after));});
  var reviews=featureAdjudicationValues();Object.keys(reviews).forEach(function(uid){var r=reviews[uid];lines.push(uid+' 裁定：'+r.before.verdict+' → '+r.after.verdict+(r.after.rationale?'｜'+r.after.rationale:''));});
  Object.keys(fingerprintAvailabilityChanges()).forEach(function(uid){var change=fingerprintAvailabilityChanges()[uid];lines.push(uid+' 指纹可用：'+change.before+' → '+change.after);});
  Object.keys(NEW_FEATURES).forEach(function(uid){var record=NEW_FEATURES[uid];lines.push(uid+' 新特征：'+record.feature_type+'｜中心 '+(record.wavelength===null?'—':record.wavelength)+'｜区间 '+(record.interval?record.interval.join('–'):'未建立')+'｜'+record.semantic);});
  if(lines.length===3)lines.push('无内容或特征裁定变化。');return lines.join('\n');
}
function previewChanges(){var dialog=document.getElementById('change_preview'),pre=document.getElementById('change_preview_text');if(!dialog||!pre)return;pre.textContent=changePreviewText();if(dialog.showModal)dialog.showModal();else dialog.setAttribute('open','');}
function discardStaleFeatureEdits(){STALE_FEATURE_EDITS={};var ok=saveFeatureEdits();refreshFeatureDirty();updateChangeSummary();if(ok)showReviewStatus('已丢弃与当前卡片冲突的旧语义草稿；当前有效编辑保留。',false);return ok;}
function setupAdjudicationWorkbench(){
  if(document.getElementById('adjudication_workbench'))return;var note=document.getElementById('note');if(!note||!note.parentNode)return;
  var style=document.createElement('style');style.textContent='.review-metadata{display:grid;grid-template-columns:minmax(140px,.7fr) minmax(120px,.35fr) minmax(260px,1.6fr);gap:8px;margin:10px 0}.review-metadata label{display:flex;flex-direction:column;gap:3px;font-size:11px;color:#52514e}.review-metadata input,.review-metadata select{padding:5px;border:1px solid #aaa;background:#fff}.review-toolbar{position:sticky;bottom:0;z-index:8;background:#fcfcfb;border-top:1px solid #ccc;padding:7px 0}.change-summary{margin:6px 0;padding:6px 8px;background:#f4f4f1;border-left:3px solid #898781}.change-summary[data-changed=true]{border-left-color:#b26a00;background:#fff8e1}.feature-adjudication{display:flex;gap:4px;margin-top:5px;min-width:220px}.feature-adjudication select{max-width:135px}.feature-review-note{width:150px}.derived-readonly{opacity:.88}.change-preview{width:min(850px,90vw);max-height:80vh}.change-preview pre{white-space:pre-wrap;word-break:break-word;background:#f7f7f5;padding:10px}.endpoint-lock-reason{color:#898781;font-size:10px}.review-conflict{color:#b26a00}@media(max-width:800px){.review-metadata{grid-template-columns:1fr}.feature-adjudication{flex-wrap:wrap}}';document.head.appendChild(style);
  var panel=document.createElement('div');panel.id='adjudication_workbench';
  var meta=document.createElement('div');meta.className='review-metadata';
  [['reviewer','审查人（本地身份，非数字签名）','text'],['review_confidence','把握度（不替代证据）','select'],['review_evidence','证据引用：S02, F003, record:…','text']].forEach(function(spec){var label=document.createElement('label'),caption=document.createElement('span');caption.textContent=spec[1];var input=document.createElement(spec[2]==='select'?'select':'input');input.id=spec[0];if(spec[2]==='select'){[['not_assessed','未评估'],['high','高'],['medium','中'],['low','低']].forEach(function(pair){var option=document.createElement('option');option.value=pair[0];option.textContent=pair[1];input.appendChild(option);});}else{input.type='text';}input.addEventListener('input',function(){storageSet(reviewMetaKey(),JSON.stringify(reviewFieldValues()));});label.appendChild(caption);label.appendChild(input);meta.appendChild(label);});panel.appendChild(meta);
  note.parentNode.insertBefore(panel,note);note.placeholder='裁定依据（必填）：为什么接受、修正、待复核或剔除？';note.setAttribute('aria-label','专家裁定依据');
  note.addEventListener('input',function(){storageSet(noteKey(),note.value);});
  document.querySelectorAll('.vb').forEach(function(button){if(button.dataset.verdict==='agreed')button.textContent='✔ 接受当前版本';if(button.dataset.verdict==='corrected')button.textContent='✎ 确认修正';if(button.dataset.verdict==='excluded')button.textContent='✖ 剔除（保留记录）';});
  var buttons=document.querySelector('.vb')?document.querySelector('.vb').parentNode:null;
  if(buttons){if(!buttons.querySelector('[data-verdict=needs_review]')){var needs=document.createElement('button');needs.type='button';needs.className='vb';needs.dataset.verdict='needs_review';needs.textContent='？ 待复核';needs.setAttribute('aria-pressed','false');needs.addEventListener('click',function(){mark('needs_review');});buttons.insertBefore(needs,buttons.querySelector('span'));}
    var preview=document.createElement('button');preview.type='button';preview.textContent='预览前后差异';preview.addEventListener('click',previewChanges);buttons.appendChild(preview);
    var resetReviews=document.createElement('button');resetReviews.type='button';resetReviews.textContent='重置特征裁定';resetReviews.addEventListener('click',resetFeatureAdjudications);buttons.appendChild(resetReviews);
    var discard=document.createElement('button');discard.type='button';discard.textContent='丢弃冲突语义草稿';discard.addEventListener('click',discardStaleFeatureEdits);buttons.appendChild(discard);
  }
  var summary=document.createElement('div');summary.id='change_summary';summary.className='change-summary';summary.setAttribute('role','status');note.parentNode.insertBefore(summary,note.nextSibling);
  var dialog=document.createElement('dialog');dialog.className='change-preview';dialog.id='change_preview';var title=document.createElement('h3');title.textContent='裁定与内容前后差异（尚未写回）';var pre=document.createElement('pre');pre.id='change_preview_text';var close=document.createElement('button');close.type='button';close.textContent='关闭';close.addEventListener('click',function(){dialog.close?dialog.close():dialog.removeAttribute('open');});dialog.appendChild(title);dialog.appendChild(pre);dialog.appendChild(close);document.body.appendChild(dialog);
  setupFeatureAdjudications();updateChangeSummary();
}
function cacheFeatureFingerprints(){
  document.querySelectorAll('pre.fingerprint-json').forEach(function(pre){
    var uid=pre.dataset.uid,details=pre.closest('.fingerprint-details'),summary=details?details.querySelector('summary'):null;
    BASE_FINGERPRINT_JSON[uid]=pre.textContent;BASE_FINGERPRINT_SUMMARY[uid]=summary?summary.textContent:'';
    try{var parsed=JSON.parse(pre.textContent),dependencyParts=parsed.parts||[];
      if(!dependencyParts.length&&parsed.disabled_from)dependencyParts=parsed.disabled_from.parts||[];
      dependencyParts.forEach(function(part){
      if(!part.source_uid)return;
      if(!RATIO_DEPENDENTS[part.source_uid])RATIO_DEPENDENTS[part.source_uid]=[];
      if(!RATIO_DEPENDENTS[part.source_uid].includes(uid))RATIO_DEPENDENTS[part.source_uid].push(uid);
    });}catch(e){showReviewStatus('指纹 JSON 无法解析，未建立 ratio 依赖：'+uid,true);}
  });
}
function featureStatusFromRow(row){
  var uid=row.dataset.fk;
  if(typeof FEATURE_STATUSES!=='undefined'&&FEATURE_STATUSES[uid])return FEATURE_STATUSES[uid];
  var text=row.cells&&row.cells.length>7?row.cells[7].textContent.trim():'';
  if(text.indexOf('geometry_unresolved')===0)return 'geometry_unresolved';
  if(text.indexOf('no_spectrum_coverage')===0)return 'no_spectrum_coverage';
  if(text.indexOf('excluded_sample')===0)return 'excluded_sample';
  if(text.indexOf('ok')===0)return 'ok';
  return null;
}
var FINGERPRINT_AVAILABILITY=typeof FINGERPRINT_AVAILABILITY!=='undefined'?FINGERPRINT_AVAILABILITY:{},BASE_AVAILABILITY={};
function defaultFingerprintAvailability(uid){
  if(Object.prototype.hasOwnProperty.call(FINGERPRINT_AVAILABILITY,uid))return FINGERPRINT_AVAILABILITY[uid]===true;
  if(HANDLES[uid])return true;
  var raw=BASE_FINGERPRINT_JSON[uid];if(!raw)return false;
  try{var parsed=typeof raw==='string'?JSON.parse(raw):raw;return parsed&&parsed.status==='recorded'&&Array.isArray(parsed.parts)&&parsed.parts.length>0;}catch(e){return false;}
}
function fingerprintAvailability(uid){return Object.prototype.hasOwnProperty.call(FINGERPRINT_AVAILABILITY,uid)?FINGERPRINT_AVAILABILITY[uid]===true:defaultFingerprintAvailability(uid);}
function currentFingerprintAvailability(){var out={};document.querySelectorAll('tr[data-fk]').forEach(function(row){out[row.dataset.fk]=fingerprintAvailability(row.dataset.fk);});return out;}
function fingerprintAvailabilityChanges(){var out={};document.querySelectorAll('tr[data-fk]').forEach(function(row){var uid=row.dataset.fk,before=BASE_AVAILABILITY[uid]===true,after=fingerprintAvailability(uid);if(before!==after)out[uid]={before:before,after:after};});return out;}
function userDisabledFingerprint(uid){
  var change=fingerprintAvailabilityChanges()[uid];if(change&&change.before===true&&change.after===false)return true;
  if(modifiedEndpoints()[uid])return true;
  var raw=BASE_FINGERPRINT_JSON[uid];if(!raw)return false;
  try{var parsed=typeof raw==='string'?JSON.parse(raw):raw;return parsed&&parsed.reason==='disabled_by_user';}catch(e){return false;}
}
function setFingerprintVisibility(uid,visible){
  ['seg-'+uid,'h-'+uid+'-L','h-'+uid+'-R','lab-'+uid].forEach(function(id){var el=document.getElementById(id);if(el)el.setAttribute('display',visible?'inline':'none');});
  var er=document.getElementById('er-'+uid);if(er&&er.parentNode)er.parentNode.style.display=visible?'':'none';
  regionRects.forEach(function(rect){if(rect.dataset.uid===uid)rect.setAttribute('display',userDisabledFingerprint(uid)?'none':'inline');});
}
function autoExtractEndpointsForCenter(ci,center){
  /* Given a user-specified center, propose endpoints from the official curve:
     1) extremum-anchored outer interval (eps-walk);
     2) narrow to the half-depth crossing (shoulders) when it stays valid.
     Returns [L,R] or null. Never invents an interval when evidence is missing. */
  if(!isFinite(center))return null;
  var anchored=extremumAnchoredEndpoints(ci,center,false);
  if(!anchored){
    /* Flat-valley fallback: half-depth crossing around the specified center,
       used when extremum anchoring fails on plateau minima. */
    var c0=SPECTRA[ci];if(!c0||!c0.x||c0.x.length<5)return null;
    var x0=c0.x,m0=nearestIdx(x0,center),yc=yAt(ci,x0[m0]);
    if(yc===null)return null;
    var leftPeak=-Infinity,rightPeak=-Infinity;
    for(var i0=0;i0<=m0;i0++)leftPeak=Math.max(leftPeak,yAt(ci,x0[i0]));
    for(var i1=m0;i1<x0.length;i1++)rightPeak=Math.max(rightPeak,yAt(ci,x0[i1]));
    var depth0=Math.min(leftPeak-yc,rightPeak-yc);
    if(!(depth0>0))return null;
    var threshold=yc+0.5*depth0,li=m0,ri=m0;
    while(li>0&&yAt(ci,x0[li])<threshold)li--;
    while(ri<x0.length-1&&yAt(ci,x0[ri])<threshold)ri++;
    var fL=x0[li],fR=x0[ri];
    return (fL<center&&center<fR&&nearestIdx(x0,fL)<nearestIdx(x0,fR))?[fL,fR]:null;
  }
  var L=anchored[0],R=anchored[1];
  var c=SPECTRA[ci],x=c.x;
  var info=continuumRemovedInfo(ci,L,R);
  if(info&&isFinite(info.depth)&&info.depth>0){
    var i0=nearestIdx(x,L),i1=nearestIdx(x,R),best=info.index;
    var threshold=1-info.depth*0.5;
    var li=best,ri=best;
    while(li>i0){
      var yl=yAt(ci,x[li-1]),crL=yl===null?null:yl/(continuumAt(yAt(ci,L),yAt(ci,R),L,R,x[li-1]));
      if(crL===null||crL>=threshold)break;
      li--;
    }
    while(ri<i1){
      var yr=yAt(ci,x[ri+1]),crR=yr===null?null:yr/(continuumAt(yAt(ci,L),yAt(ci,R),L,R,x[ri+1]));
      if(crR===null||crR>=threshold)break;
      ri++;
    }
    var nL=x[li],nR=x[ri];
    if(nL<center&&center<nR&&nL<nR&&nearestIdx(x,nL)<nearestIdx(x,nR))return [nL,nR];
  }
  return (L<center&&center<R)?[L,R]:null;
}
function extremumAnchoredEndpoints(ci,center,isPeak){
  var c=SPECTRA[ci];if(!c||!c.x||c.x.length<5)return null;
  var x=c.x,y=c.y,n=x.length,eps=1e-4;
  var i=nearestIdx(x,center);
  if(y[i]<=-1e30)return null;
  if(isPeak){while(i>0&&y[i-1]>=y[i])i--;while(i<n-1&&y[i+1]>=y[i])i++;}
  else{while(i>0&&y[i-1]<=y[i])i--;while(i<n-1&&y[i+1]<=y[i])i++;}
  var m=i;
  var l=m,r=m;
  if(isPeak){while(l>0&&y[l-1]<=y[l]+eps)l--;while(r<n-1&&y[r+1]<=y[r]+eps)r++;}
  else{while(l>0&&y[l-1]>=y[l]-eps)l--;while(r<n-1&&y[r+1]>=y[r]-eps)r++;}
  if(r-l<3||l===m||r===m)return null;
  return [x[l],x[r]];
}
function initialFeatureEndpoints(uid,manualRequest){
  var availabilityBefore=defaultFingerprintAvailability(uid);
  if(HANDLES[uid]){
    var draft=NEW_FEATURES[uid];if(!draft||!draft.interval)return true;
    var dc=SPECTRA[draft.curve],dl=draft.interval[0],dr=draft.interval[1];
    if(!dc||!dc.record||!isFinite(dl)||!isFinite(dr)||dl>=dr||dl<dc.x[0]||dr>dc.x[dc.x.length-1]||nearestIdx(dc.x,dl)>=nearestIdx(dc.x,dr)){showReviewStatus(uid+' 输入区间无效，请修正后再开启。',true);return false;}
    if(draft.feature_type==='band'&&!isFinite(draft.wavelength)){showReviewStatus(uid+' 独立带必须先给出中心波长。',true);return false;}
    if(draft.feature_type==='band'&&isFinite(draft.wavelength)&&!(dl<draft.wavelength&&draft.wavelength<dr)){showReviewStatus(uid+' 中心必须位于输入区间内部。',true);return false;}
    HANDLES[uid].curve=draft.curve;HANDLES[uid].L=dl;HANDLES[uid].R=dr;HANDLES[uid].wl=draft.feature_type==='band'?draft.wavelength:(dl+dr)/2;updateSeg(uid);return true;
  }
  var row=document.querySelector('tr[data-fk="'+uid+'"]'),type=manualFingerprintType(uid),status=featureStatusFromRow(row)||'geometry_unresolved',record=NEW_FEATURES[uid],curve=record&&Number.isInteger(record.curve)?record.curve:0;
  if(!supportsManualFingerprint(uid)){showReviewStatus(uid+' ratio请通过组成带裁定，其他未知类型需先登记原生几何。',true);return false;}
  if(status==='no_spectrum_coverage'){showReviewStatus(uid+' 没有光谱覆盖，不能建立指纹端点。',true);return false;}
  while(curve<SPECTRA.length&&!SPECTRA[curve].record)curve++;
  if(curve>=SPECTRA.length){showReviewStatus(uid+' 没有可用于建立指纹的官方曲线。',true);return false;}
  var left=record&&record.interval?record.interval[0]:null,right=record&&record.interval?record.interval[1]:null,raw=BASE_FINGERPRINT_JSON[uid];
  if(raw){try{var parsed=typeof raw==='string'?JSON.parse(raw):raw,parts=parsed&&parsed.status==='recorded'?parsed.parts:[];if(parts&&parts.length===1){var part=parts[0];if(part&&isFinite(part.left)&&isFinite(part.right)&&Number.isInteger(part.curve)&&SPECTRA[part.curve]&&SPECTRA[part.curve].record){left=part.left;right=part.right;curve=part.curve;}}}catch(e){}}
  var declared=typeof FEATURE_INTERVALS!=='undefined'?FEATURE_INTERVALS[uid]:null;
  if((left===null||right===null)&&Array.isArray(declared)&&declared.length===2){left=declared[0];right=declared[1];}
  var c=SPECTRA[curve];if(!c||!c.record){showReviewStatus(uid+' 记录区间未绑定可核验的官方曲线。',true);return false;}
  var x=c.x,center=null,waveInput=row?row.querySelector('.new-feature-wave'):null;
  if(record&&isFinite(record.wavelength))center=record.wavelength;
  else if(waveInput&&isFinite(+waveInput.value))center=+waveInput.value;
  else if(row&&row.cells&&row.cells[0])center=parseFloat(row.cells[0].textContent);
  var centered=type==='band'||type==='peak'||type==='edge'||type==='transmission_edge'||type==='inflection',allowCenterRepair=manualRequest===true||manualFingerprintUnlocked(uid);
  if(centered&&!isFinite(center)){showReviewStatus(uid+' 请先给出特征中心，再建立人工指纹区间。',true);return false;}
  if(left!==null&&right!==null){
    if(left<x[0]&&x[0]-left<=1e-5)left=x[0];if(right>x[x.length-1]&&right-x[x.length-1]<=1e-5)right=x[x.length-1];
    if(!record&&(!isFinite(left)||!isFinite(right)||left>=right||left<x[0]||right>x[x.length-1]||nearestIdx(x,left)>=nearestIdx(x,right))){left=null;right=null;}
  }
  if(left===null||right===null){
    if(type==='band'||type==='peak'){
      var anchored=extremumAnchoredEndpoints(curve,center,type==='peak');
      if(anchored){left=anchored[0];right=anchored[1];}
    }
    if(left===null||right===null){
      if(isFinite(center)){var boundedCenter=Math.max(x[0],Math.min(x[x.length-1],center)),index=nearestIdx(x,boundedCenter),radius=centered?5:2,li=Math.max(0,index-radius),ri=Math.min(x.length-1,index+radius);left=x[li];right=x[ri];}
      else{left=Math.max(XV[0],x[0]);right=Math.min(XV[1],x[x.length-1]);if(left>=right){left=x[0];right=x[x.length-1];}}
    }
  }
  if(left<x[0]&&x[0]-left<=1e-5)left=x[0];
  if(right>x[x.length-1]&&right-x[x.length-1]<=1e-5)right=x[x.length-1];
  if(!isFinite(left)||!isFinite(right)||left>=right||left<x[0]||right>x[x.length-1]||nearestIdx(x,left)>=nearestIdx(x,right)){showReviewStatus(uid+' 无法生成合法初始端点，请检查曲线范围。',true);return false;}
  if(centered&&isFinite(center)&&!(left<center&&center<right)&&!allowCenterRepair){showReviewStatus(uid+' 初始端点未包住中心，请先人工解锁并同时裁定中心。',true);return false;}
  if(centered&&isFinite(center)&&!(left<center&&center<right))showReviewStatus(uid+' 旧中心不在候选区间内；请同时应用人工中心，服务端将按新区间和中心复核。',true);
  var handleCenter=centered||isFinite(center)?center:(left+right)/2;
  HANDLES[uid]={curve:curve,L:left,R:right,wl:handleCenter,draggable:true,status:status,user_created:!!record,manual_adjudication_created:!record,manual_initial:{curve:curve,L:left,R:right,wl:handleCenter}};
  if(NEW_FEATURES[uid]){NEW_FEATURES[uid].interval=[left,right];NEW_FEATURES[uid].curve=curve;if(row){row.querySelector('.new-feature-left').value=left;row.querySelector('.new-feature-right').value=right;}saveNewFeatures();}
  BASE_ENDPOINTS[uid]={L:null,R:null,curve:-1,sensor:'',record:'',measurement:''};BASE_CENTERS[uid]=handleCenter;if(BASE_AVAILABILITY[uid]===undefined)BASE_AVAILABILITY[uid]=availabilityBefore;
  if(typeof ENDPOINT_CAPABILITIES!=='undefined')ENDPOINT_CAPABILITIES[uid]={editable:true,reason:status==='geometry_unresolved'?'provisional_geometry':''};
  ensureFeatureEndpointArtifacts(uid);setupEndpointEditor(uid);if(type==='band')adaptStatedCenterToCR(uid);return true;
}
function updateDependentRatioAvailability(componentUid){
  (RATIO_DEPENDENTS[componentUid]||[]).forEach(function(ratioUid){
    var parts=[];try{var parsed=JSON.parse(BASE_FINGERPRINT_JSON[ratioUid]||'{"parts":[]}');parts=parsed.parts||[];if(!parts.length&&parsed.disabled_from)parts=parsed.disabled_from.parts||[];}catch(e){}
    var enabled=parts.length>0&&parts.every(function(part){return !part.source_uid||fingerprintAvailability(part.source_uid);});
    FINGERPRINT_AVAILABILITY[ratioUid]=enabled;setFingerprintVisibility(ratioUid,enabled);updateFingerprintJSON(ratioUid);
  });
}
function setFingerprintAvailability(uid,enabled){
  var type=manualFingerprintType(uid),row=document.querySelector('tr[data-fk="'+uid+'"]');
  if(type==='ratio'){showReviewStatus(uid+' ratio可用性由组成带自动级联，不能建立伪区间。',true);return false;}
  if(!supportsManualFingerprint(uid)){showReviewStatus(uid+' 该类型尚未登记原生区间几何。',true);return false;}
  if(enabled&&featureStatusFromRow(row)==='no_spectrum_coverage'){showReviewStatus(uid+' 没有光谱覆盖，不能开启指纹。',true);return false;}
  if(enabled&&!initialFeatureEndpoints(uid))return false;
  if(enabled&&HANDLES[uid]&&typeof ENDPOINT_CAPABILITIES!=='undefined')ENDPOINT_CAPABILITIES[uid]={editable:manualFingerprintUnlocked(uid)||HANDLES[uid].draggable!==false,reason:manualFingerprintUnlocked(uid)?'human_fingerprint_adjudication':HANDLES[uid].status==='geometry_unresolved'?'provisional_geometry':''};
  FINGERPRINT_AVAILABILITY[uid]=enabled;DERIVED_SEMANTIC_DIRTY[uid]=true;if(NEW_FEATURES[uid]&&HANDLES[uid])markNewFeatureGeometryEstablished(uid);setFingerprintVisibility(uid,enabled);updateDependentRatioAvailability(uid);updateFingerprintJSON(uid);updateNewFeatureComputedSemantic(uid);
  var ok=saveEnds();ok=storageSet('v3_fingerprint_availability_'+SAMPLE_ID,JSON.stringify(currentFingerprintAvailability()))&&ok;updateChangeSummary();return ok;
}
function ensureAvailabilityControl(uid){
  var row=document.querySelector('tr[data-fk="'+uid+'"]');if(!row)return;
  if(BASE_AVAILABILITY[uid]===undefined)BASE_AVAILABILITY[uid]=defaultFingerprintAvailability(uid);
  var cell=row.cells&&row.cells[6];if(!cell)return;
  var type=manualFingerprintType(uid),existing=cell.querySelector('.fingerprint-availability-toggle');
  if(type==='ratio'){
    if(!cell.querySelector('.ratio-adjudication-note')){var ratioNote=document.createElement('small');ratioNote.className='ratio-adjudication-note';ratioNote.textContent='ratio通过组成带裁定并自动级联，不建立独立区间';cell.insertBefore(ratioNote,cell.firstChild);}return;
  }
  if(!supportsManualFingerprint(uid))return;
  var unavailable=featureStatusFromRow(row)==='no_spectrum_coverage';
  if(!existing){
    var label=document.createElement('label');label.className='fingerprint-availability-toggle';var input=document.createElement('input');input.type='checkbox';input.id='availability-'+uid;input.checked=defaultFingerprintAvailability(uid);input.disabled=unavailable;input.setAttribute('aria-label',uid+' 指纹可用开关');if(unavailable)input.title='没有光谱覆盖，不能伪造指纹';input.addEventListener('change',function(){if(!setFingerprintAvailability(uid,input.checked))input.checked=!input.checked;});label.appendChild(input);label.appendChild(document.createTextNode('指纹可用'));cell.insertBefore(label,cell.firstChild);
  }
  if(!HANDLES[uid]&&!cell.querySelector('[data-manual-fingerprint-launcher="'+uid+'"]')){
    var launch=document.createElement('button');launch.type='button';launch.className='manual-fingerprint-launcher';launch.dataset.manualFingerprintLauncher=uid;launch.textContent='建立人工指纹';launch.disabled=unavailable;launch.title=unavailable?'没有光谱覆盖':'从记录区间或官方曲线建立可编辑候选；before端点保持为空，确认修正后才写回';launch.addEventListener('click',function(){unlockManualFingerprint(uid);});cell.appendChild(launch);
  }
}
function setupFingerprintAvailability(){
  if(!document.getElementById('fingerprint-availability-style')){var style=document.createElement('style');style.id='fingerprint-availability-style';style.textContent='.fingerprint-availability-toggle{display:inline-flex;align-items:center;gap:3px;margin:0 6px 4px 0;font-size:11px;white-space:nowrap}.fingerprint-availability-toggle input{margin:0}';document.head.appendChild(style);}
  document.querySelectorAll('tr[data-fk]').forEach(function(row){ensureAvailabilityControl(row.dataset.fk);});
  var raw=storageGet('v3_fingerprint_availability_'+SAMPLE_ID);if(raw){try{var saved=JSON.parse(raw)||{};Object.keys(saved).forEach(function(uid){if(document.querySelector('tr[data-fk="'+uid+'"]')&&saved[uid]!==fingerprintAvailability(uid))setFingerprintAvailability(uid,saved[uid]);});}catch(e){showReviewStatus('指纹可用性草稿无法解析，已使用当前卡片状态。',true);}}
  document.querySelectorAll('tr[data-fk]').forEach(function(row){setFingerprintVisibility(row.dataset.fk,fingerprintAvailability(row.dataset.fk));updateFingerprintJSON(row.dataset.fk);});
}
function ensureFeatureEndpointArtifacts(uid){
  var h=HANDLES[uid];if(!h||!specEl)return;
  var yl=yAt(h.curve,h.L),yr=yAt(h.curve,h.R);
  if(!document.getElementById('seg-'+uid))specEl.appendChild(mk('line',{id:'seg-'+uid,x1:pxData(h.L),y1:yl===null?0:pyData(yl),x2:pxData(h.R),y2:yr===null?0:pyData(yr),stroke:'#898781','stroke-width':1.2,'stroke-dasharray':'5,3',opacity:0.9}));
  ['L','R'].forEach(function(side){
    if(document.getElementById('h-'+uid+'-'+side))return;
    var y=side==='L'?yl:yr;
    specEl.appendChild(mk('circle',{id:'h-'+uid+'-'+side,class:'handle','data-feat':uid,'data-side':side,cx:pxData(h[side]),cy:y===null?0:pyData(y),r:6,fill:'#fff',stroke:'#0b0b0b','stroke-width':2,style:'cursor:ew-resize;touch-action:none',opacity:0.95}));
  });
  if(!document.getElementById('lab-'+uid))specEl.appendChild(mk('text',{id:'lab-'+uid,x:pxData((h.L+h.R)/2),y:yl===null||yr===null?0:(pyData(yl)+pyData(yr))/2+3,'font-size':10,'text-anchor':'middle',fill:'#52514e'},uid));
  if(!document.getElementById('er-'+uid)){
    var row=document.querySelector('tr[data-fk="'+uid+'"]'),wrapper=document.createElement('div');wrapper.style.fontSize='12px';wrapper.dataset.fk=uid;wrapper.addEventListener('click',function(){hlFeat(uid);});
    var waveInput=row?row.querySelector('.new-feature-wave'):null,wavelength=waveInput?waveInput.value:(row&&row.cells&&row.cells.length?row.cells[0].textContent.trim():'');
    wrapper.appendChild(document.createTextNode(uid+' @ '+wavelength+'µm: '));
    var er=document.createElement('span');er.id='er-'+uid;er.textContent='—';wrapper.appendChild(er);
    var readouts=Array.prototype.slice.call(document.querySelectorAll('span[id^="er-"]'));
    if(readouts.length){var anchor=readouts[readouts.length-1].parentNode;anchor.parentNode.insertBefore(wrapper,anchor.nextSibling);}
    else specEl.parentNode.insertBefore(wrapper,specEl);
  }
}
function ensureFeatureRegionHandles(){
  document.querySelectorAll('tr[data-fk]').forEach(function(row){
    var uid=row.dataset.fk;
    if(FEATURE_TYPES[uid]!=='feature_region'||(typeof FEATURE_POLARITIES!=='undefined'&&FEATURE_POLARITIES[uid]!=='present'))return;
    if(HANDLES[uid]){ensureFeatureEndpointArtifacts(uid);return;}
    var raw=BASE_FINGERPRINT_JSON[uid],fingerprint=null;
    if(!raw)return;
    try{fingerprint=typeof raw==='string'?JSON.parse(raw):raw;}catch(e){return;}
    if(!fingerprint||fingerprint.status!=='recorded'||!Array.isArray(fingerprint.parts)||fingerprint.parts.length!==1)return;
    var part=fingerprint.parts[0],curve=part.curve;
    if(!Number.isInteger(curve)||!SPECTRA[curve]||part.sensor!==SPECTRA[curve].sensor||typeof part.left!=='number'||typeof part.right!=='number'||!isFinite(part.left)||!isFinite(part.right)||part.left>=part.right)return;
    var x=SPECTRA[curve].x,left=part.left,right=part.right;
    if(left<x[0]){if(x[0]-left>1e-5)return;left=x[0];}
    if(right>x[x.length-1]){if(right-x[x.length-1]>1e-5)return;right=x[x.length-1];}
    if(left>=right||nearestIdx(x,left)>=nearestIdx(x,right))return;
    var status=featureStatusFromRow(row);if(!status)return;
    HANDLES[uid]={curve:curve,L:left,R:right,draggable:status!=='no_spectrum_coverage'&&status!=='excluded_sample',status:status,derived_from_fingerprint:true};
    if(typeof ENDPOINT_CAPABILITIES!=='undefined')ENDPOINT_CAPABILITIES[uid]={editable:(status==='ok'||status==='geometry_unresolved')&&HANDLES[uid].draggable,reason:status==='geometry_unresolved'?'provisional_geometry':status==='no_spectrum_coverage'?'no_usable_spectrum':status==='excluded_sample'?'excluded_sample_requires_reference_review':''};
    ensureFeatureEndpointArtifacts(uid);
  });
}
function ensurePeakHandles(){
  document.querySelectorAll('tr[data-fk]').forEach(function(row){
    var uid=row.dataset.fk;if(FEATURE_TYPES[uid]!=='peak')return;
    if(HANDLES[uid]){ensureFeatureEndpointArtifacts(uid);return;}
    var raw=BASE_FINGERPRINT_JSON[uid],fingerprint=null;if(!raw)return;
    try{fingerprint=typeof raw==='string'?JSON.parse(raw):raw;}catch(e){return;}
    if(!fingerprint||fingerprint.status!=='recorded'||!Array.isArray(fingerprint.parts))return;
    var status=featureStatusFromRow(row);if(status!=='ok')return;
    var part=fingerprint.parts.find(function(candidate){return candidate&&Number.isInteger(candidate.curve)&&SPECTRA[candidate.curve]&&typeof candidate.left==='number'&&typeof candidate.right==='number'&&isFinite(candidate.left)&&isFinite(candidate.right)&&candidate.left<candidate.right;});if(!part)return;
    var curve=part.curve,x=SPECTRA[curve].x,left=part.left,right=part.right;
    if(left<x[0]){if(x[0]-left>1e-5)return;left=x[0];}
    if(right>x[x.length-1]){if(right-x[x.length-1]>1e-5)return;right=x[x.length-1];}
    if(left>=right||nearestIdx(x,left)>=nearestIdx(x,right))return;
    var center=parseFloat(row.cells&&row.cells[0]?row.cells[0].textContent:'');if(!isFinite(center))center=(left+right)/2;
    HANDLES[uid]={curve:curve,L:left,R:right,wl:center,draggable:true,status:'ok',derived_from_fingerprint:true};
    if(typeof ENDPOINT_CAPABILITIES!=='undefined')ENDPOINT_CAPABILITIES[uid]={editable:true,reason:''};
    ensureFeatureEndpointArtifacts(uid);
  });
}
function ensureEdgeHandles(){
  document.querySelectorAll('tr[data-fk]').forEach(function(row){
    var uid=row.dataset.fk;if(FEATURE_TYPES[uid]!=='edge'&&FEATURE_TYPES[uid]!=='transmission_edge'&&FEATURE_TYPES[uid]!=='inflection')return;
    if(HANDLES[uid]){ensureFeatureEndpointArtifacts(uid);return;}
    var raw=BASE_FINGERPRINT_JSON[uid],fingerprint=null;if(!raw)return;
    try{fingerprint=typeof raw==='string'?JSON.parse(raw):raw;}catch(e){return;}
    if(!fingerprint||fingerprint.status!=='recorded'||!Array.isArray(fingerprint.parts))return;
    var status=featureStatusFromRow(row);if(status!=='ok')return;
    if(fingerprint.parts.length!==1)return;
    var part=fingerprint.parts[0];
    if(!part||!Number.isInteger(part.curve)||!SPECTRA[part.curve]||typeof part.left!=='number'||typeof part.right!=='number'||!isFinite(part.left)||!isFinite(part.right)||part.left>=part.right)return;
    var curve=part.curve,x=SPECTRA[curve].x,left=part.left,right=part.right;
    if(left<x[0]){if(x[0]-left>1e-5)return;left=x[0];}
    if(right>x[x.length-1]){if(right-x[x.length-1]>1e-5)return;right=x[x.length-1];}
    if(left>=right||nearestIdx(x,left)>=nearestIdx(x,right))return;
    var center=parseFloat(row.cells&&row.cells[0]?row.cells[0].textContent:'');if(!isFinite(center))center=(left+right)/2;
    HANDLES[uid]={curve:curve,L:left,R:right,wl:center,draggable:true,status:'ok',derived_from_fingerprint:true};
    if(typeof ENDPOINT_CAPABILITIES!=='undefined')ENDPOINT_CAPABILITIES[uid]={editable:true,reason:''};
    ensureFeatureEndpointArtifacts(uid);
  });
}
function ensureOtherIntervalHandles(){
  document.querySelectorAll('tr[data-fk]').forEach(function(row){
    var uid=row.dataset.fk,type=manualFingerprintType(uid);
    if(!supportsManualFingerprint(uid)||type==='band'||type==='feature_region'||type==='peak'||type==='edge'||type==='transmission_edge'||type==='inflection')return;
    if(HANDLES[uid]){ensureFeatureEndpointArtifacts(uid);return;}
    if(Object.prototype.hasOwnProperty.call(FINGERPRINT_AVAILABILITY,uid)&&FINGERPRINT_AVAILABILITY[uid]===false)return;
    var raw=BASE_FINGERPRINT_JSON[uid],fingerprint=null;if(!raw)return;
    try{fingerprint=typeof raw==='string'?JSON.parse(raw):raw;}catch(e){return;}
    if(!fingerprint||fingerprint.status!=='recorded'||!Array.isArray(fingerprint.parts)||fingerprint.parts.length!==1)return;
    var part=fingerprint.parts[0],curve=part.curve;
    if(!part||!Number.isInteger(curve)||!SPECTRA[curve]||part.sensor!==SPECTRA[curve].sensor||typeof part.left!=='number'||typeof part.right!=='number'||!isFinite(part.left)||!isFinite(part.right)||part.left>=part.right)return;
    var x=SPECTRA[curve].x,left=part.left,right=part.right;
    if(left<x[0]){if(x[0]-left>1e-5)return;left=x[0];}
    if(right>x[x.length-1]){if(right-x[x.length-1]>1e-5)return;right=x[x.length-1];}
    if(left>=right||nearestIdx(x,left)>=nearestIdx(x,right))return;
    var status=featureStatusFromRow(row);if(!status)return;
    var center=parseFloat(row.cells&&row.cells[0]?row.cells[0].textContent:'');if(!isFinite(center))center=(left+right)/2;
    HANDLES[uid]={curve:curve,L:left,R:right,wl:center,draggable:status!=='no_spectrum_coverage'&&status!=='excluded_sample',status:status,derived_from_fingerprint:true};
    if(typeof ENDPOINT_CAPABILITIES!=='undefined')ENDPOINT_CAPABILITIES[uid]={editable:(status==='ok'||status==='geometry_unresolved')&&HANDLES[uid].draggable,reason:status==='geometry_unresolved'?'provisional_geometry':status==='no_spectrum_coverage'?'no_usable_spectrum':status==='excluded_sample'?'excluded_sample_requires_reference_review':''};
    ensureFeatureEndpointArtifacts(uid);
  });
}
