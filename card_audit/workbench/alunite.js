(function(){
  'use strict';
  var entry=document.body&&document.body.dataset?document.body.dataset.sample||'':'';
  if(!entry)return;
  function node(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
  function fmt(value,digits){return typeof value==='number'&&isFinite(value)?value.toFixed(digits===undefined?4:digits):'未决';}
  function stateText(state){
    var labels={
      relative_lower_crystallization_temperature_candidate_not_confirmed:'相对较低结晶温度候选（未确认）',
      relative_higher_crystallization_temperature_candidate_not_confirmed:'相对较高结晶温度候选（未确认）',
      relative_high_crystallization_temperature_candidate_conditional_on_Al_deficiency:'较高结晶温度候选，须满足 Al 缺乏条件（未确认）',
      temperature_unresolved_reference_sample_and_controls_required:'温度参照与控制条件不足，保持未决',
      temperature_unresolved_no_qualified_matched_band:'缺少合格的同带比较，保持未决',
      temperature_unresolved_mixed_relative_depth_pattern:'不同带的深度方向不一致，保持未决'
    };
    return labels[state]||state||'未决';
  }
  function controlText(value){return value==='satisfied'?'已满足':'证据缺失';}
  var panel=node('section','alunite-reasoning-panel');
  panel.id='alunite-reasoning-panel';
  panel.setAttribute('aria-live','polite');
  var style=node('style','', '.alunite-reasoning-panel{border:1px solid #b9c9dc;background:#f7fafc;border-radius:6px;padding:12px 14px;margin:12px 0 16px}.alunite-reasoning-panel h3{margin:0 0 8px}.alunite-reasoning-panel h4{margin:12px 0 5px}.alunite-reasoning-panel .ar-note{color:#4c5968;font-size:12px;line-height:1.55}.alunite-reasoning-panel .ar-candidate{color:#174a7c;font-weight:600}.alunite-reasoning-panel .ar-warning{color:#8a4b08}.alunite-reasoning-panel .ar-boundary{margin-top:9px;font-size:11px;color:#59636e}.alunite-reasoning-panel table{margin-top:6px;background:#fff}.alunite-reasoning-panel td,.alunite-reasoning-panel th{vertical-align:top}.alunite-reasoning-panel pre{max-height:360px;overflow:auto;white-space:pre-wrap;word-break:break-all;background:#fff;padding:7px;border:1px solid #d6dce2;font-size:10px}.alunite-reasoning-panel a{color:#175d9c}');
  panel.appendChild(style);
  panel.appendChild(node('h3','','类型化知识推理：Na/K 与结晶温度（候选）'));
  panel.appendChild(node('div','ar-note','只读应用。保留专家原文、既有裁定与主库，不把带位或带深直接转换为确定成分或绝对温度。'));
  panel.appendChild(node('div','ar-note','正在读取推理证据……'));
  var table=document.getElementById('feature-semantic-table');
  var anchor=table?table.previousElementSibling:null;
  if(anchor&&anchor.tagName==='H3')anchor.parentNode.insertBefore(panel,anchor);
  else if(table)table.parentNode.insertBefore(panel,table);
  else document.body.appendChild(panel);
  function clearStatus(){var status=panel.querySelectorAll('.ar-note');for(var i=status.length-1;i>=0;i--)if(status[i].textContent.indexOf('正在读取')===0)status[i].remove();}
  function compositionSection(result){
    var section=node('div','ar-composition');
    section.appendChild(node('h4','','1. 带位 → Na/K 成分约束'));
    var composition=result.composition||{},label=composition.label_composition;
    if(label){
      section.appendChild(node('div','ar-note','样品名标识：K='+fmt(label.K_fraction,2)+'，Na='+fmt(label.Na_fraction,2)+'，K/Na='+fmt(label.K_Na_ratio,3)+'。该配比来自条目名，不是光谱反演验证。'));
    }else{
      section.appendChild(node('div','ar-note ar-warning','当前没有可独立验证的同仪器定标，未给出 K/Na 数值；禁止向富 K 端元外推。'));
    }
    var series=composition.series;
    if(series&&series.bands){
      var tableEl=node('table'),head=node('tr');
      ['诊断带','同仪器子系列','带位与趋势','定标状态'].forEach(function(text){head.appendChild(node('th','',text));});tableEl.appendChild(head);
      series.bands.forEach(function(band){
        var groups=band.instrument_groups||[];
        var groupText=groups.map(function(group){return group.sensor+'/'+group.measurement+'：'+group.point_count+' 点';}).join('；')||'无';
        var positions=groups.map(function(group){
          var points=(band.points||[]).filter(function(point){return point.sensor===group.sensor&&point.measurement===group.measurement;});
          return group.sensor+'/'+group.measurement+'：'+points.map(function(point){return 'K'+fmt(point.K_fraction,2)+'→'+fmt(point.CR_center_um,4);}).join('，')+'；'+group.observed_direction;
        }).join('\n')||'未决';
        var row=node('tr');
        row.appendChild(node('td','',band.band_key));
        row.appendChild(node('td','',groupText));
        row.appendChild(node('td','',positions));
        row.appendChild(node('td','',band.calibration_state==='candidate_series_only'?'系列候选，未独立验证':'同仪器定标不足，保持未决'));
        tableEl.appendChild(row);
      });
      section.appendChild(tableEl);
      section.appendChild(node('div','ar-note','不同仪器的带位不合并定标；两点同仪器子系列只作观察，不构成稳定比例反演。'));
    }else{
      section.appendChild(node('div','ar-note','当前只保留本卡带位观察，不执行 Na/K 数值反演。'));
    }
    var unassigned=(result.features||[]).filter(function(feature){return !feature.band_key;});
    if(unassigned.length)section.appendChild(node('div','ar-note','另有 '+unassigned.length+' 条吸收带未纳入本规则的四组诊断带定标／比较；它们保留为独立观测，不自动附加成分或温度含义。'));
    return section;
  }
  function temperatureSection(result){
    var section=node('div','ar-temperature'),temperature=result.temperature||{};
    section.appendChild(node('h4','','2. 带深 → 相对结晶温度候选'));
    section.appendChild(node('div','ar-candidate',stateText(temperature.state)));
    if(temperature.reference_entry){
      var line=node('div','ar-note','参照样本：');
      if(temperature.reference_card){
        var link=node('a','',temperature.reference_entry);link.href='/'+encodeURIComponent(temperature.reference_card);line.appendChild(link);
      }else line.appendChild(document.createTextNode(temperature.reference_entry));
      section.appendChild(line);
    }
    var comparisons=temperature.comparisons||[];
    if(comparisons.length){
      var tableEl=node('table'),head=node('tr');
      ['诊断带','本卡深度','参照深度','本卡/参照','观察状态'].forEach(function(text){head.appendChild(node('th','',text));});tableEl.appendChild(head);
      comparisons.forEach(function(row){
        var tr=node('tr');
        tr.appendChild(node('td','',row.band_key));
        tr.appendChild(node('td','',fmt(row.target_depth,5)));
        tr.appendChild(node('td','',fmt(row.reference_depth,5)));
        tr.appendChild(node('td','',fmt(row.depth_ratio_target_over_reference,3)));
        tr.appendChild(node('td','',row.qualified_same_band_comparison?'同带、同仪器、同几何，可供复核':'比较前提不足，未决'));
        tableEl.appendChild(tr);
      });
      section.appendChild(tableEl);
    }
    var controls=temperature.required_controls||{},names={
      matched_instrument_and_geometry:'同仪器与同几何',Al_deficiency:'Al 缺乏证据',Na_K_and_phase_composition:'Na/K 与相组成',
      grain_size_and_saturation:'粒度与饱和条件',independent_temperature_evidence:'独立温度证据'
    };
    var keys=Object.keys(controls);
    if(keys.length)section.appendChild(node('div','ar-note','控制条件：'+keys.map(function(key){return (names[key]||key)+'='+controlText(controls[key]);}).join('；')+'。'));
    section.appendChild(node('div','ar-note','带深是 CR 几何量，不等同于积分吸收强度；这里不输出绝对温度。'));
    return section;
  }
  fetch('/api/alunite-reasoning?entry='+encodeURIComponent(entry),{headers:{Accept:'application/json'}}).then(function(response){
    return response.json().then(function(data){if(!response.ok)throw new Error(data.error||'推理接口错误');return data;});
  }).then(function(result){
    clearStatus();
    panel.appendChild(compositionSection(result));
    panel.appendChild(temperatureSection(result));
    panel.appendChild(node('div','ar-boundary','H_state=not_independently_evaluated ｜ confidence=not_assessed ｜ writeback_eligible=false'));
    var details=node('details'),summary=node('summary','','查看只读推理证据 JSON'),pre=node('pre','',JSON.stringify(result,null,2));
    details.appendChild(summary);details.appendChild(pre);panel.appendChild(details);
  }).catch(function(error){
    clearStatus();panel.appendChild(node('div','ar-note ar-warning','候选推理读取失败：'+error.message+'。原始解析卡与人工裁定功能不受影响。'));
  });
})();
