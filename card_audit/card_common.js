var W=780,H=300,ML=46,MR=10,MT=12,MB=26;
var XD=BOUNDS?BOUNDS.xd.slice():[0.3,2.5];
var YD=BOUNDS?BOUNDS.yd.slice():[0,1];
var XV=XD.slice(),YV=YD.slice();
var SVGNS='http://www.w3.org/2000/svg';
var SERIES_COLORS=['#2a78d6','#eb6834','#1baf7a','#eda100','#e87ba4','#008300','#6250d6','#e34948'];
var SERIES_DASHES=['','6 4','2 4','8 3 2 3','12 4','4 2 4 6','1 4','10 2 2 2','7 2 7 6','3 2 3 2 3 6'];
var SAMPLE_ID=document.body?document.body.dataset.sample||'':'';
var MEMORY_STORE={},STORAGE_FAILED=false,reviewStatusEl=null,tipEl=null,hoverlineEl=null;
var HOVER_X=null,HOVER_Y=0,DRAG=null,PAN=null,RAF=null,regionRects=[],BASE_ENDPOINTS={},FEATURE_TYPES={},FEATURE_VALUE_KINDS={},PROMINENCE_FEATURES={},BASE_FEATURE_TEXT={},STALE_FEATURE_EDITS={},BASE_FINGERPRINT_JSON={},BASE_FINGERPRINT_SUMMARY={},RATIO_DEPENDENTS={},ACTIVE_FEATURE=null;
function pxData(v){return ML+(v-XV[0])/Math.max(XV[1]-XV[0],1e-9)*(W-ML-MR);}
function pyData(v){return MT+(YV[1]-v)/Math.max(YV[1]-YV[0],1e-9)*(H-MT-MB);}
function dataX(px){return XV[0]+(px-ML)/(W-ML-MR)*(XV[1]-XV[0]);}
function dataY(py){return YV[1]-(py-MT)/(H-MT-MB)*(YV[1]-YV[0]);}
function fmt(v){return v>=10?v.toFixed(0):(v>=1?v.toFixed(1):v.toFixed(2));}
var TICKS=[0.002,0.005,0.01,0.02,0.05,0.1,0.2,0.5,1,2,5,10,20,50,100];
function mk(tag,attrs,txt){var e=document.createElementNS(SVGNS,tag);for(var k in attrs)e.setAttribute(k,attrs[k]);if(txt!==undefined)e.textContent=txt;return e;}
function seriesColor(i){return i<SERIES_COLORS.length?SERIES_COLORS[i]:'#52514e';}
function featureColor(uid){var index=Object.keys(HANDLES).indexOf(uid);return index>=0&&index<SERIES_COLORS.length?SERIES_COLORS[index]:'#52514e';}
function seriesDash(i){return SERIES_DASHES[i]||'1 4';}
function seriesName(i){
  var base=SPECTRA[i]&&SPECTRA[i].sensor?SPECTRA[i].sensor:'spectrum';
  var duplicate=SPECTRA.filter(function(c){return c.sensor===base;}).length>1;
  return 'S'+(i+1)+' '+base+(duplicate?' #'+(i+1):'');
}
function renderGrid(){
  var g=document.getElementById('grid');if(!g)return;g.innerHTML='';g.setAttribute('aria-hidden','true');
  var span=XV[1]-XV[0],step=TICKS[0],maxTicks=specEl&&specEl.clientWidth<560?6:12;
  for(var i=0;i<TICKS.length;i++){step=TICKS[i];if(span/step<=maxTicks)break;}
  var v=Math.ceil(XV[0]/step)*step;
  for(;v<=XV[1];v+=step){
    var x=pxData(v).toFixed(1);
    g.appendChild(mk('line',{x1:x,y1:MT,x2:x,y2:H-MB,stroke:'#e1e0d9','stroke-width':1}));
    g.appendChild(mk('text',{x:x,y:H-MB+14,'font-size':9,'text-anchor':'middle',fill:'#52514e'},fmt(v)));
  }
  var ys=YV[1]-YV[0],ystep=ys/4;
  for(var k=1;k<4;k++){var yv=YV[0]+ystep*k;var y=pyData(yv).toFixed(1);
    g.appendChild(mk('line',{x1:ML,y1:y,x2:W-MR,y2:y,stroke:'#f0efec','stroke-width':1}));
    g.appendChild(mk('text',{x:ML-4,y:(+y)+3,'font-size':8,'text-anchor':'end',fill:'#898781'},yv.toFixed(2)));
  }
  g.appendChild(mk('text',{x:ML+(W-ML-MR)/2,y:H-2,'font-size':9,'text-anchor':'middle',fill:'#52514e'},'Wavelength (um)'));
  g.appendChild(mk('text',{x:10,y:MT+(H-MT-MB)/2,'font-size':9,'text-anchor':'middle',fill:'#52514e',transform:'rotate(-90 10 '+(MT+(H-MT-MB)/2)+')'},'Reflectance'));
  var hint=document.getElementById('zoomhint');
  if(hint)hint.textContent=fmt(XV[0])+' – '+fmt(XV[1])+' µm';
}
function nearestIdx(arr,v){if(!arr.length)return -1;var lo=0,hi=arr.length-1;while(hi-lo>1){var m=(lo+hi)>>1;if(arr[m]<v)lo=m;else hi=m;}return (arr[hi]-v)<(v-arr[lo])?hi:lo;}
function renderCurves(){
  var g=document.getElementById('curves');if(!g)return;g.innerHTML='';g.setAttribute('clip-path','url(#plotClip)');
  SPECTRA.forEach(function(c,i){
    var n=c.x.length;if(n<2||c.x[n-1]<XV[0]||c.x[0]>XV[1])return;
    var i0=Math.max(0,nearestIdx(c.x,XV[0])-1),i1=Math.min(n-1,nearestIdx(c.x,XV[1])+1),pts=[];
    for(var j=i0;j<=i1;j++)pts.push(pxData(c.x[j]).toFixed(1)+','+pyData(c.y[j]).toFixed(1));
    if(pts.length<2)return;
    var attrs={points:pts.join(' '),fill:'none',stroke:seriesColor(i),'stroke-width':2,'stroke-linejoin':'round','stroke-linecap':'round','vector-effect':'non-scaling-stroke'};
    if(seriesDash(i))attrs['stroke-dasharray']=seriesDash(i);
    g.appendChild(mk('polyline',attrs));
  });
}
function renderRegions(){
  regionRects.forEach(function(r){
    var a=+r.dataset.start,b=+r.dataset.end;
    if(!isFinite(a)||!isFinite(b)||b<=a)return;
    var x=pxData(a),w=pxData(b)-x;
    r.setAttribute('x',x.toFixed(1));r.setAttribute('y',MT);r.setAttribute('width',Math.max(0,w).toFixed(1));r.setAttribute('height',H-MT-MB);
  });
}
function renderHover(){
  if(!hoverlineEl||!tipEl)return;
  if(HOVER_X===null||HOVER_X<XV[0]||HOVER_X>XV[1]){hideHover();return;}
  var x=pxData(HOVER_X);
  hoverlineEl.removeAttribute('display');hoverlineEl.setAttribute('x1',x.toFixed(1));hoverlineEl.setAttribute('x2',x.toFixed(1));
  tipEl.textContent='';tipEl.style.display='block';
  var title=document.createElement('div');title.className='tip-title';title.textContent='λ '+HOVER_X.toFixed(4)+' µm';tipEl.appendChild(title);
  var n=0;
  SPECTRA.forEach(function(c,i){
    if(!c.x.length||HOVER_X<c.x[0]||HOVER_X>c.x[c.x.length-1])return;
    var idx=nearestIdx(c.x,HOVER_X),row=document.createElement('div');row.className='tip-row';
    var key=document.createElement('span');key.className='tip-key';key.style.borderTopColor=seriesColor(i);key.style.borderTopStyle=seriesDash(i)?'dashed':'solid';
    var val=document.createElement('strong');val.className='tip-val';val.textContent=c.y[idx].toFixed(4);
    var name=document.createElement('span');name.className='tip-series';name.textContent=seriesName(i);
    row.appendChild(key);row.appendChild(val);row.appendChild(name);tipEl.appendChild(row);n++;
  });
  if(!n){var empty=document.createElement('div');empty.className='tip-empty';empty.textContent='当前波长处无光谱覆盖';tipEl.appendChild(empty);}
  var r=specEl.getBoundingClientRect(),sx=r.left+(x/W)*r.width;
  var left=Math.min(window.innerWidth-tipEl.offsetWidth-8,Math.max(8,sx+12));
  var top=Math.min(window.innerHeight-tipEl.offsetHeight-8,Math.max(8,HOVER_Y+12));
  tipEl.style.left=left+'px';tipEl.style.top=top+'px';
}
function refreshAll(){
  if(RAF!==null){cancelAnimationFrame(RAF);RAF=null;}
  renderGrid();renderRegions();renderCurves();Object.keys(HANDLES).forEach(updateStatedCenterDisplay);Object.keys(HANDLES).forEach(updateSeg);updateFeatureEmphasis();renderHover();updateReferenceToolbar();
}
function requestRefresh(){if(RAF!==null)return;RAF=requestAnimationFrame(function(){RAF=null;refreshAll();});}
function clampView(){
  var full=XD[1]-XD[0],minx=Math.max(1e-4,full/2000),span=XV[1]-XV[0];
  if(span<minx){var m=(XV[0]+XV[1])/2;span=minx;XV=[m-span/2,m+span/2];}
  if(span>=full){XV=XD.slice();}
  else if(XV[0]<XD[0]){XV[0]=XD[0];XV[1]=XD[0]+span;}
  else if(XV[1]>XD[1]){XV[1]=XD[1];XV[0]=XD[1]-span;}
  var miny=1e-4;
  if(YV[1]-YV[0]<miny){var m2=(YV[0]+YV[1])/2;YV=[m2-miny/2,m2+miny/2];}
}
function resetView(){XV=XD.slice();YV=YD.slice();hideHover();refreshAll();}
function zoomBy(factor){var cx=(XV[0]+XV[1])/2,span=(XV[1]-XV[0])*factor;XV=[cx-span/2,cx+span/2];clampView();hideHover();refreshAll();}
var specEl=null;
function onWheel(e){
  e.preventDefault();hideHover();
  var r=specEl.getBoundingClientRect();
  var px=(e.clientX-r.left)*(W/r.width),py=(e.clientY-r.top)*(H/r.height);
  var f=e.deltaY<0?0.82:1.22;
  if(e.shiftKey){var v=dataY(Math.max(MT,Math.min(H-MB,py)));
    YV[0]=v-(v-YV[0])*f;YV[1]=v+(YV[1]-v)*f;
  }else{var w=dataX(Math.max(ML,Math.min(W-MR,px)));
    XV[0]=w-(w-XV[0])*f;XV[1]=w+(XV[1]-w)*f;}
  clampView();refreshAll();
}
function yAt(ci,w){var c=SPECTRA[ci];if(!c||!c.x.length||w<c.x[0]||w>c.x[c.x.length-1])return null;var i=nearestIdx(c.x,w);return c.y[i];}
function minInfo(ci,a,b){
  var c=SPECTRA[ci];if(!c||!c.x.length)return null;
  var i0=nearestIdx(c.x,a),i1=nearestIdx(c.x,b);if(i1<i0){var t=i0;i0=i1;i1=t;}
  var best=i0;for(var i=i0;i<=i1;i++)if(c.y[i]<c.y[best])best=i;
  return {value:c.y[best],wavelength:c.x[best],index:best};
}
function minIn(ci,a,b){var m=minInfo(ci,a,b);return m?m.value:null;}
function bandReferenceInfo(uid){
  var h=HANDLES[uid];if(!h||!isFinite(h.bp))return null;
  var c=SPECTRA[h.curve];if(!c||!c.x.length||h.bp<h.L||h.bp>h.R||h.bp<c.x[0]||h.bp>c.x[c.x.length-1])return null;
  var index=nearestIdx(c.x,h.bp);
  return {value:c.y[index],wavelength:c.x[index],index:index};
}
function continuumAt(yl,yr,a,b,w){return yl+(yr-yl)*(w-a)/Math.max(b-a,1e-12);}
function continuumRemovedInfo(ci,a,b){
  var c=SPECTRA[ci];if(!c||!c.x.length)return null;var yl=yAt(ci,a),yr=yAt(ci,b);if(yl===null||yr===null)return null;
  var i0=nearestIdx(c.x,a),i1=nearestIdx(c.x,b);if(i1<i0){var t=i0;i0=i1;i1=t;}var best=null;
  for(var i=i0;i<=i1;i++){var continuum=continuumAt(yl,yr,a,b,c.x[i]);if(Math.abs(continuum)<1e-12)continue;var cr=c.y[i]/continuum;if(!best||cr<best.cr)best={value:c.y[i],wavelength:c.x[i],index:i,cr:cr,depth:1-cr};}
  return best;
}
function safeDepth(minimum,reference){return isFinite(minimum)&&isFinite(reference)&&Math.abs(reference)>1e-12?1-minimum/reference:null;}
var DERIVED_SEMANTIC_DIRTY={};
function peakGeometryInfo(ci,center,a,b){
  var c=SPECTRA[ci];if(!c||!c.x.length||!isFinite(a)||!isFinite(b))return null;
  var li=nearestIdx(c.x,a),ri=nearestIdx(c.x,b);if(!(li<ri))return null;
  var left=c.x[li],right=c.x[ri],yl=c.y[li],yr=c.y[ri],values=[],best=null,rawPeakIndex=li;
  for(var i=li;i<=ri;i++){
    if(c.y[i]>c.y[rawPeakIndex])rawPeakIndex=i;
    var continuum=yl+(c.x[i]-left)/(right-left)*(yr-yl);if(!(continuum>0))return null;
    var cr=c.y[i]/continuum,item={index:i,cr:cr,raw:c.y[i],continuum:continuum};values.push(item);if(!best||cr>best.cr)best=item;
  }
  if(!best)return null;var prominence=best.cr-1;if(!(prominence>0))return null;
  var threshold=1+prominence/2,leftIndex=null,rightIndex=null;
  for(var k=li+1;k<=best.index;k++)if(values[k-li-1].cr<threshold&&values[k-li].cr>=threshold){leftIndex=k;break;}
  for(var m=best.index+1;m<=ri;m++)if(values[m-li-1].cr>threshold&&values[m-li].cr<=threshold)rightIndex=m;
  if(leftIndex===null||rightIndex===null)return null;
  var halfLeft=c.x[best.index]-c.x[leftIndex],halfRight=c.x[rightIndex]-c.x[best.index];
  return {method:'peak',geometry_model:'endpoint_linear_continuum_cr_max',center:center,peak_pos:c.x[best.index],center_offset:c.x[best.index]-center,peak_val:best.cr,base_val:1,prominence:prominence,relative_prominence:prominence/best.cr,cr_peak:best.cr,raw_peak_pos:c.x[rawPeakIndex],raw_peak_val:c.y[rawPeakIndex],continuum_at_peak:best.continuum,half_left:c.x[leftIndex],half_right:c.x[rightIndex],width:c.x[rightIndex]-c.x[leftIndex],left_half_width:halfLeft,right_half_width:halfRight,half_width_ratio:halfRight?halfLeft/halfRight:null,full_left:left,full_right:right,left_val:yl,right_val:yr,endpoint_mean:(yl+yr)/2,cr_at_endpoint:best.index===li||best.index===ri};
}
function continuumPeakInfo(ci,a,b){
  var c=SPECTRA[ci];if(!c||!c.x.length)return null;var i0=nearestIdx(c.x,a),i1=nearestIdx(c.x,b);if(i1<i0){var t=i0;i0=i1;i1=t;}var best=null;
  for(var i=i0;i<=i1;i++){var yl=yAt(ci,a),yr=yAt(ci,b),continuum=continuumAt(yl,yr,a,b,c.x[i]);if(Math.abs(continuum)<1e-12)continue;var cr=c.y[i]/continuum;if(!best||cr>best.cr)best={value:c.y[i],wavelength:c.x[i],index:i,cr:cr};}
  return best;
}
function updateNewFeatureComputedSemantic(uid){
  var record=NEW_FEATURES[uid];if(!record&&!DERIVED_SEMANTIC_DIRTY[uid])return;
  var featureType=record?record.feature_type:(FEATURE_TYPES[uid]||'').toLowerCase(),trendType={upturn:true,downturn:true,flat_region:true,saturation:true,reflectance_feature:true}[featureType]===true;if(!record&&featureType!=='band'&&featureType!=='feature_region'&&featureType!=='peak'&&!trendType)return;if(!record&&featureType!=='peak'&&PROMINENCE_FEATURES[uid])return;
  var el=featureFieldElement(uid,'computed_semantic');if(!el)return;
  var h=HANDLES[uid],text='geometry_unresolved',centerWavelength=h&&typeof h.wl==='number'&&isFinite(h.wl)?h.wl:(h?(h.L+h.R)/2:NaN);
  if(h&&!fingerprintAvailability(uid))text='fingerprint_unavailable';
  else if(h){
    var c=SPECTRA[h.curve];
    if(c&&c.x&&c.x.length>1){
      var li=nearestIdx(c.x,h.L),ri=nearestIdx(c.x,h.R);
      if(li<ri){
        var left=c.x[li],right=c.x[ri];
        if(featureType==='feature_region'||trendType){
          var n=ri-li+1,mx=0,my=0,i;
          for(i=li;i<=ri;i++){mx+=c.x[i];my+=c.y[i];}mx/=n;my/=n;
          var numerator=0,denominator=0,variance=0;
          for(i=li;i<=ri;i++){numerator+=(c.x[i]-mx)*(c.y[i]-my);denominator+=(c.x[i]-mx)*(c.x[i]-mx);variance+=(c.y[i]-my)*(c.y[i]-my);}
          var slope=denominator>0?numerator/denominator:NaN,cv=my!==0?Math.sqrt(variance/n)/my:NaN;
          var meta=typeof FEATURE_COMPONENTS!=='undefined'?FEATURE_COMPONENTS[uid]:null,centers=meta?meta.component_uids.map(function(componentUid){return meta.centers[componentUid];}).filter(function(value){return isFinite(value);}):[];
          if(trendType){var h2=HANDLES[uid],prefix=h2&&h2.status==='geometry_unresolved'?'provisional ':'a ';text=prefix+featureType+' interval '+left.toFixed(4)+'–'+right.toFixed(4)+' µm (slope='+(isFinite(slope)?slope.toFixed(3):'unresolved')+', cv='+(isFinite(cv)?cv.toFixed(3):'unresolved')+')';}
          else if(!record&&centers.length>1)text='composite feature_region '+left.toFixed(4)+'–'+right.toFixed(4)+' µm with overlapping components near '+centers.map(function(value){return value.toFixed(3);}).join(' and ')+' µm (slope='+(isFinite(slope)?slope.toFixed(3):'unresolved')+', cv='+(isFinite(cv)?cv.toFixed(3):'unresolved')+')';
          else if(!record&&centers.length===1)text='feature_region '+left.toFixed(4)+'–'+right.toFixed(4)+' µm with component near '+centers[0].toFixed(3)+' µm (slope='+(isFinite(slope)?slope.toFixed(3):'unresolved')+', cv='+(isFinite(cv)?cv.toFixed(3):'unresolved')+')';
          else text=(record?'provisional ':'')+'features in the '+left.toFixed(3)+'–'+right.toFixed(3)+' µm interval (slope='+(isFinite(slope)?slope.toFixed(3):'unresolved')+', cv='+(isFinite(cv)?cv.toFixed(3):'unresolved')+')';
        }else if(featureType==='peak'){
          var info=peakGeometryInfo(h.curve,centerWavelength,h.L,h.R);
          if(info){text=(record?'provisional ':'')+'a reflectance peak near '+info.peak_pos.toFixed(3)+' microns (prominence='+info.prominence.toFixed(3)+')'+(left!==undefined?' (fingerprint interval='+left.toFixed(4)+'–'+right.toFixed(4)+' µm)':'');}
        }else{
          var info=continuumRemovedInfo(h.curve,left,right);
          if(info&&isFinite(info.depth)){var kind=info.depth>0?'absorption with CR minimum':'non-absorption CR minimum';text=(record?'provisional ':'')+kind+' at '+info.wavelength.toFixed(4)+' µm (depth='+info.depth.toFixed(3)+', endpoint width='+(right-left).toFixed(3)+' µm)';}
        }
      }
    }
  }
  el.textContent=text;if(BASE_FEATURE_TEXT[uid])BASE_FEATURE_TEXT[uid].computed_semantic=text;el.classList.remove('feature-edit-dirty');
}
function updateSeg(uid){
  var h=HANDLES[uid];if(!h)return;
  ['L','R'].forEach(function(side){
    var el=document.getElementById('h-'+uid+'-'+side);if(!el)return;
    var w=h[side],y=yAt(h.curve,w);
    if(y===null||w<XV[0]||w>XV[1]){el.setAttribute('display','none');return;}
    el.removeAttribute('display');
    el.setAttribute('cx',pxData(w).toFixed(1));
    el.setAttribute('cy',pyData(y).toFixed(1));
    el.setAttribute('aria-valuenow',w.toFixed(5));
  });
  var yl=yAt(h.curve,h.L),yr=yAt(h.curve,h.R),valid=yl!==null&&yr!==null;
  var minfo=valid?continuumRemovedInfo(h.curve,h.L,h.R):null;
  var centerWavelength=typeof h.wl==='number'&&isFinite(h.wl)?h.wl:(h.L+h.R)/2;
  var centerInside=centerWavelength>h.L&&centerWavelength<h.R;
  var featureType=(FEATURE_TYPES[uid]||'').toLowerCase(),rangeFeature=FEATURE_VALUE_KINDS[uid]==='range_interval'||featureType==='feature_region',peakFeature=featureType==='peak';
  var supportsDepth=(!featureType||featureType==='band')&&!PROMINENCE_FEATURES[uid]&&!peakFeature,peakInfo=peakFeature&&valid?peakGeometryInfo(h.curve,centerWavelength,h.L,h.R):null;
  var lineDepth=null;
  if(valid&&minfo&&centerInside&&supportsDepth){
    lineDepth=minfo.depth;
  }
  var seg=document.getElementById('seg-'+uid);
  if(seg){
    if(!valid)seg.setAttribute('display','none');
    else{seg.removeAttribute('display');seg.setAttribute('x1',pxData(h.L).toFixed(1));seg.setAttribute('y1',pyData(yl).toFixed(1));seg.setAttribute('x2',pxData(h.R).toFixed(1));seg.setAttribute('y2',pyData(yr).toFixed(1));}
  }
  var lab=document.getElementById('lab-'+uid);
  if(lab){
    if(!valid)lab.textContent='';
    else if(!rangeFeature&&!centerInside)lab.textContent='中心不在端点内';
    else if(peakFeature&&!peakInfo)lab.textContent='无有效峰';
    else if(!rangeFeature&&!supportsDepth)lab.textContent='非吸收带';
    else if(supportsDepth&&!minfo)lab.textContent='无有效最低点';
    else{lab.setAttribute('x',pxData((h.L+h.R)/2).toFixed(1));lab.setAttribute('y',((pyData(yl)+pyData(yr))/2+3).toFixed(1));lab.textContent=uid;lab.setAttribute('paint-order','stroke');lab.setAttribute('stroke','#fcfcfb');lab.setAttribute('stroke-width','3');lab.setAttribute('stroke-linejoin','round');lab.setAttribute('pointer-events','none');}
  }
  ['L','R'].forEach(function(side){var input=document.getElementById('edit-'+uid+'-'+side);if(input&&document.activeElement!==input)input.value=h[side];});
  var er=document.getElementById('er-'+uid);
  if(er){
    var prefix='端点 '+h.L.toFixed(4)+' – '+h.R.toFixed(4),suffix=h.status==='geometry_unresolved'?' | provisional':'';
    if(valid&&(featureType==='band'||peakFeature)){
      var c2=SPECTRA[h.curve],eps2=1e-4;
      if(c2&&c2.x&&c2.x.length>2){
        var il=nearestIdx(c2.x,h.L),ir=nearestIdx(c2.x,h.R);
        var lAnchor=il<=0||il>=c2.x.length-1||(c2.y[il]>=c2.y[il-1]-eps2&&c2.y[il]>=c2.y[il+1]-eps2);
        var rAnchor=ir<=0||ir>=c2.x.length-1||(c2.y[ir]>=c2.y[ir-1]-eps2&&c2.y[ir]>=c2.y[ir+1]-eps2);
        if(!lAnchor||!rAnchor)suffix+=' | 参考：端点未在局部极大值';
      }
    }
    var capability=endpointCapability(uid);if(!capability.editable)suffix+=' | 不可调：'+capability.reason;
    if(!valid)er.textContent=prefix+'（曲线范围外）'+suffix;
    else if(peakFeature)er.textContent=prefix+(peakInfo?' | peak(CR)='+peakInfo.peak_pos.toFixed(4)+' | prominence='+peakInfo.prominence.toFixed(3):' | 无有效峰')+suffix;
    else if(rangeFeature)er.textContent=prefix+(featureType==='edge'?' | 吸收边区间，不计算独立带 depth':featureType==='feature_region'?' | 区域指纹，不计算独立带 depth':' | 区间参考，不计算独立带 depth')+suffix;
    else if(!centerInside)er.textContent=prefix+' | 中心 '+centerWavelength.toFixed(4)+' 不在端点内，请调整'+suffix;
    else if(!supportsDepth)er.textContent=prefix+' | 非吸收带，不计算 depth'+suffix;
    else if(!minfo)er.textContent=prefix+' | 无有效最低点，未计算 depth'+suffix;
    else er.textContent=prefix+' | min(CR)='+minfo.wavelength.toFixed(4)+' | depth(CR)='+(lineDepth===null?'—':lineDepth.toFixed(3))+suffix;
  }
  updateNewFeatureComputedSemantic(uid);
  updateFingerprintJSON(uid);
  updateRatioFingerprints(uid);
  setFingerprintVisibility(uid,fingerprintAvailability(uid));
}
function capturePointer(el,e){try{if(el&&el.setPointerCapture)el.setPointerCapture(e.pointerId);}catch(_){ }}
document.addEventListener('pointerdown',function(e){
  if(e.button!==0)return;
  var t=e.target;
  if(t.classList&&t.classList.contains('handle')){
    var h=HANDLES[t.dataset.feat];
    if(!h||!endpointCapability(t.dataset.feat).editable)return;
    setActiveFeature(t.dataset.feat);
    DRAG={el:t,uid:t.dataset.feat,side:t.dataset.side,pointerId:e.pointerId};DERIVED_SEMANTIC_DIRTY[t.dataset.feat]=true;capturePointer(t,e);hideHover();e.preventDefault();return;}
  if(specEl&&t.closest&&t.closest('#spec')===specEl){
    PAN={x0:e.clientX,y0:e.clientY,xv:XV.slice(),yv:YV.slice(),shift:e.shiftKey,pointerId:e.pointerId};capturePointer(specEl,e);hideHover();e.preventDefault();}
});
document.addEventListener('pointermove',function(e){
  if(PAN){
    if(e.pointerId!==PAN.pointerId)return;
    var r=specEl.getBoundingClientRect();
    var dx=(e.clientX-PAN.x0)*(W/r.width),dy=(e.clientY-PAN.y0)*(H/r.height);
    var sx=(PAN.xv[1]-PAN.xv[0])/(W-ML-MR),sy=(PAN.yv[1]-PAN.yv[0])/(H-MT-MB);
    XV[0]=PAN.xv[0]-dx*sx;XV[1]=PAN.xv[1]-dx*sx;
    PAN.shift=e.shiftKey;if(PAN.shift){YV[0]=PAN.yv[0]+dy*sy;YV[1]=PAN.yv[1]+dy*sy;}
    clampView();requestRefresh();return;}
  if(!DRAG||e.pointerId!==DRAG.pointerId)return;
  var r2=specEl.getBoundingClientRect();
  var xv2=(e.clientX-r2.left)*(W/r2.width);
  var w=dataX(Math.max(ML,Math.min(W-MR,xv2)));
  var c=SPECTRA[HANDLES[DRAG.uid].curve];
  w=Math.max(c.x[0],Math.min(c.x[c.x.length-1],w));
  var idx=nearestIdx(c.x,w);
  if(DRAG.side==='L'){
    var ri=nearestIdx(c.x,HANDLES[DRAG.uid].R);idx=Math.min(idx,Math.max(0,ri-1));
  }else{
    var li=nearestIdx(c.x,HANDLES[DRAG.uid].L);idx=Math.max(idx,Math.min(c.x.length-1,li+1));
  }
  w=c.x[idx];
  HANDLES[DRAG.uid][DRAG.side]=w;updateSeg(DRAG.uid);
});
function endPointer(e){
  var changed=false;
  if(DRAG&&(!e||e.pointerId===DRAG.pointerId)){var uid=DRAG.uid;adaptStatedCenterToCR(uid);saveEnds();syncNewFeatureFromHandle(uid);DRAG=null;changed=true;updateChangeSummary();}
  if(PAN&&(!e||e.pointerId===PAN.pointerId)){PAN=null;changed=true;}
  if(changed)refreshAll();
}
document.addEventListener('pointerup',endPointer);
document.addEventListener('pointercancel',endPointer);
window.addEventListener('blur',function(){endPointer(null);});
function endsKey(){return 'v3_ends_'+SAMPLE_ID;}
function verdictKey(){return 'v3_card_verdict_'+SAMPLE_ID;}
function noteKey(){return 'v3_card_note_'+SAMPLE_ID;}
function reviewMetaKey(){return 'v3_review_meta_'+SAMPLE_ID;}
function featureVerdictKey(){return 'v3_feature_verdicts_'+SAMPLE_ID;}
function lastExportStateKey(){return 'v3_last_export_state_'+SAMPLE_ID;}
function showReviewStatus(text,warning){
  if(!document.body)return;
  if(!reviewStatusEl){reviewStatusEl=document.createElement('span');reviewStatusEl.id='review_status';reviewStatusEl.className='review-status';reviewStatusEl.setAttribute('role','status');reviewStatusEl.setAttribute('aria-live','polite');var note=document.getElementById('note');if(note&&note.parentNode)note.parentNode.insertBefore(reviewStatusEl,note.nextSibling);else document.body.appendChild(reviewStatusEl);}
  reviewStatusEl.textContent=text;reviewStatusEl.classList.toggle('warn',!!warning);
}
function storageGet(k){if(Object.prototype.hasOwnProperty.call(MEMORY_STORE,k))return MEMORY_STORE[k];try{var s=window.localStorage;if(s)return s.getItem(k);}catch(e){STORAGE_FAILED=true;}return null;}
function storageSet(k,v){try{var s=window.localStorage;if(s){s.setItem(k,v);delete MEMORY_STORE[k];return true;}}catch(e){ }STORAGE_FAILED=true;MEMORY_STORE[k]=v;showReviewStatus('浏览器本地存储不可用；本次更改仅暂存于当前页面，导出文件只能用于恢复，不能正式写回。',true);return false;}
var MANUAL_FINGERPRINT_ADJUDICATION={};
var MANUAL_FINGERPRINT_TYPES={band:true,feature_region:true,peak:true,edge:true,transmission_edge:true,inflection:true,upturn:true,downturn:true,flat_region:true,saturation:true,reflectance_feature:true};
function manualFingerprintKey(){return 'v3_manual_fingerprint_'+SAMPLE_ID;}
function manualFingerprintType(uid){var row=document.querySelector('tr[data-fk="'+uid+'"]');return (FEATURE_TYPES[uid]||(row&&row.cells&&row.cells[1]?row.cells[1].textContent.trim():'')).toLowerCase();}
function supportsManualFingerprint(uid){return MANUAL_FINGERPRINT_TYPES[manualFingerprintType(uid)]===true;}
function manualFingerprintUnlocked(uid){return MANUAL_FINGERPRINT_ADJUDICATION[uid]===true;}
function loadManualFingerprintAdjudication(){
  var raw=storageGet(manualFingerprintKey()),saved={};if(!raw)return;
  try{saved=JSON.parse(raw)||{};}catch(e){showReviewStatus('人工指纹裁定状态无法解析，已保持锁定。',true);return;}
  Object.keys(saved).forEach(function(uid){var row=document.querySelector('tr[data-fk="'+uid+'"]');if(saved[uid]!==true||!row||!supportsManualFingerprint(uid)||featureStatusFromRow(row)==='no_spectrum_coverage')return;MANUAL_FINGERPRINT_ADJUDICATION[uid]=true;if(HANDLES[uid]){HANDLES[uid].draggable=true;if(typeof ENDPOINT_CAPABILITIES!=='undefined')ENDPOINT_CAPABILITIES[uid]={editable:true,reason:'human_fingerprint_adjudication'};}});
}
function saveManualFingerprintAdjudication(){return storageSet(manualFingerprintKey(),JSON.stringify(MANUAL_FINGERPRINT_ADJUDICATION));}
function unlockManualFingerprint(uid){
  var type=manualFingerprintType(uid),row=document.querySelector('tr[data-fk="'+uid+'"]');
  if(type==='ratio'){showReviewStatus(uid+' 是ratio诊断；请分别裁定其组成带，ratio指纹会自动级联。',true);return false;}
  if(!row||!supportsManualFingerprint(uid)){showReviewStatus(uid+' 缺少可裁定的原生区间特征。',true);return false;}
  if(featureStatusFromRow(row)==='no_spectrum_coverage'){showReviewStatus(uid+' 没有光谱覆盖，不能伪造指纹端点。',true);return false;}
  if(!HANDLES[uid]&&!initialFeatureEndpoints(uid,true))return false;
  if(BASE_AVAILABILITY[uid]===undefined)BASE_AVAILABILITY[uid]=defaultFingerprintAvailability(uid);
  FINGERPRINT_AVAILABILITY[uid]=true;MANUAL_FINGERPRINT_ADJUDICATION[uid]=true;HANDLES[uid].draggable=true;
  if(typeof ENDPOINT_CAPABILITIES!=='undefined')ENDPOINT_CAPABILITIES[uid]={editable:true,reason:'human_fingerprint_adjudication'};
  var launcher=document.querySelector('[data-manual-fingerprint-launcher="'+uid+'"]');if(launcher)launcher.remove();
  var oldEditor=document.querySelector('[data-endpoint-editor="'+uid+'"]');if(oldEditor)oldEditor.remove();setupEndpointEditor(uid);
  ['L','R'].forEach(function(side){var el=document.getElementById('h-'+uid+'-'+side);if(!el)return;el.setAttribute('r','6');el.setAttribute('stroke','#0b0b0b');el.setAttribute('fill','#fff');el.setAttribute('opacity','0.95');el.setAttribute('aria-disabled','false');el.style.cursor='ew-resize';if(!el.dataset.manualKeyBound){el.dataset.manualKeyBound='true';el.addEventListener('keydown',function(e){handleKeydown(uid,side,e);});}});
  updateSeg(uid);setFingerprintVisibility(uid,true);updateDependentRatioAvailability(uid);saveEnds();saveManualFingerprintAdjudication();updateChangeSummary();showReviewStatus(uid+' 已解锁人工指纹裁定；仅在修改后点击“确认修正”才写回，样本排除与未解析状态不自动改变。',false);return true;
}
function endpointCapability(uid){
  if(!fingerprintAvailability(uid))return {editable:false,reason:'disabled_by_user'};
  var h=HANDLES[uid];if(!h)return {editable:false,reason:'缺少端点记录'};
  if(manualFingerprintUnlocked(uid))return {editable:true,reason:'human_fingerprint_adjudication'};
  if(typeof ENDPOINT_CAPABILITIES!=='undefined'&&ENDPOINT_CAPABILITIES[uid])return ENDPOINT_CAPABILITIES[uid];
  var type=(FEATURE_TYPES[uid]||'').toLowerCase();
  if(h.draggable!==true)return {editable:false,reason:'固定端点'};
  if(h.status==='no_spectrum_coverage'||h.status==='excluded_sample')return {editable:false,reason:'无可用光谱或样本已排除'};
  if(type==='feature_region'){
    var fp=BASE_FINGERPRINT_JSON[uid],recorded=false;
    if(fp){try{var parsed=typeof fp==='string'?JSON.parse(fp):fp;recorded=!!(parsed&&parsed.status==='recorded'&&parsed.parts&&parsed.parts.length);}catch(e){recorded=false;}}
    if(!recorded)return {editable:false,reason:'缺少已记录指纹'};
    if(h.status==='geometry_unresolved')return {editable:true,reason:'provisional_geometry'};
    return {editable:h.status==='ok',reason:h.status==='ok'?'':'当前状态不支持端点编辑'};
  }
  if(type==='peak'){
    if(h.status==='geometry_unresolved')return {editable:true,reason:'provisional_geometry'};
    if(h.status==='ok')return {editable:true,reason:''};
    return {editable:false,reason:'当前状态不支持端点编辑'};
  }
  if(type!=='band')return {editable:false,reason:'该几何类型不支持通用端点编辑'};
  return {editable:true,reason:''};
}
function referenceCurveCapability(uid){
  var h=HANDLES[uid],type=(FEATURE_TYPES[uid]||'').toLowerCase(),fp=BASE_FINGERPRINT_JSON[uid],recorded=false;
  if(fp){try{var parsed=typeof fp==='string'?JSON.parse(fp):fp;recorded=parsed&&parsed.status==='recorded';}catch(e){recorded=false;}}
  if(!h||SPECTRA.length<2)return {editable:false,reason:'缺少多参考光谱'};
  if(type!=='band'&&type!=='feature_region'&&type!=='peak')return {editable:false,reason:'该几何类型不支持参考切换'};
  if(!recorded)return {editable:false,reason:'缺少已记录指纹'};
  if(h.status==='no_spectrum_coverage')return {editable:false,reason:'无可用光谱覆盖'};
  if(h.status==='excluded_sample')return {editable:true,reason:'excluded_sample_reference_only'};
  if(h.status==='ok'||h.status==='geometry_unresolved')return {editable:true,reason:''};
  return {editable:false,reason:'当前状态不支持参考切换'};
}
function saveEnds(){var m={};Object.keys(HANDLES).forEach(function(u){var b=BASE_ENDPOINTS[u]||{},c=SPECTRA[HANDLES[u].curve]||{};m[u]={L:HANDLES[u].L,R:HANDLES[u].R,curve:HANDLES[u].curve,record:c.record||'',before_L:b.L,before_R:b.R,before_curve:b.curve,before_record:b.record||''};});return storageSet(endsKey(),JSON.stringify(m));}
function loadEnds(){
  var s=storageGet(endsKey());if(!s)return;
  var m;try{m=JSON.parse(s);}catch(e){showReviewStatus('旧端点记录无法解析，已使用初始端点。',true);return;}
  var applied=0,invalid=0,stale=0;
  Object.keys(m||{}).forEach(function(u){
    var h=HANDLES[u],v=m[u],b=BASE_ENDPOINTS[u];if(!h||!v||!b)return;
    var endpointEditable=endpointCapability(u).editable,referenceEditable=referenceCurveCapability(u).editable;
    if(!endpointEditable&&!referenceEditable){invalid++;return;}
    if(!endpointEditable&&(+v.L!==b.L||+v.R!==b.R)){invalid++;return;}
    if(v.before_L!==b.L||v.before_R!==b.R||(v.before_curve!==undefined&&v.before_curve!==b.curve)||(v.before_record&&v.before_record!==(b.record||''))){stale++;return;}
    var selected=v.curve===undefined?h.curve:+v.curve,l=+v.L,r=+v.R,c=SPECTRA[selected];
    if(c&&Number.isInteger(selected)&&selected>=0&&selected<SPECTRA.length&&isFinite(l)&&isFinite(r)&&l<r&&l>=c.x[0]&&r<=c.x[c.x.length-1]&&nearestIdx(c.x,l)<nearestIdx(c.x,r)){h.curve=selected;h.L=l;h.R=r;if(l!==b.L||r!==b.R||selected!==b.curve)DERIVED_SEMANTIC_DIRTY[u]=true;applied++;}else invalid++;
  });
  if(stale)showReviewStatus('有 '+stale+' 条端点草稿基于旧卡片版本，未应用；请恢复初始端点后重新裁定。',true);
  else if(invalid)showReviewStatus('有 '+invalid+' 条旧端点记录无效或不可编辑，已忽略。',true);
}
function legacyGet(k){return location.protocol==='file:'?storageGet(k):null;}
function syncReview(){
  var v=storageGet(verdictKey())||(baselineReview().sample||{}).verdict||'pending';
  var vd=document.getElementById('vd');if(vd)vd.textContent=v;
  document.querySelectorAll('.vb').forEach(function(b){var on=b.dataset.verdict===v;b.classList.toggle('on',on);b.setAttribute('aria-pressed',on?'true':'false');});
}
function baselineReview(){return typeof REVIEW_BASELINE==='object'&&REVIEW_BASELINE?REVIEW_BASELINE:{sample:{},features:{}};}
function reviewFieldValues(){
  var reviewer=document.getElementById('reviewer'),confidence=document.getElementById('review_confidence'),evidence=document.getElementById('review_evidence');
  return {reviewer:reviewer?reviewer.value.trim():'',confidence:confidence?confidence.value:'not_assessed',evidence:evidence?evidence.value:'',reviewed_at:baselineReview().sample.reviewed_at||''};
}
function evidenceRefs(){
  var raw=reviewFieldValues().evidence,out=[];
  raw.split(/[\n,;]+/).forEach(function(token){var v=token.trim();if(!v)return;if(/^S\d+$/i.test(v))v='sentence:'+v.toUpperCase();else if(/^F\d+$/i.test(v))v='feature:'+v.toUpperCase();else if(/^splib07a_.*\.txt$/i.test(v))v='record:'+v;if(!out.includes(v))out.push(v);});
  return out;
}
function currentReview(noteText){
  var meta=reviewFieldValues();return {reviewer:meta.reviewer,rationale:(noteText||'').trim(),confidence:meta.confidence,evidence_refs:evidenceRefs(),reviewed_at:new Date().toISOString()};
}
function loadReview(){
  var base=baselineReview().sample||{},v=storageGet(verdictKey()),n=storageGet(noteKey()),meta={},raw=storageGet(reviewMetaKey());
  if(raw){try{meta=JSON.parse(raw)||{};}catch(e){showReviewStatus('旧审查人信息无法解析，请重新填写。',true);}}
  var note=document.getElementById('note');if(note)note.value=n!==null?n:(base.rationale||base.note||'');
  ['reviewer','confidence','evidence'].forEach(function(field){var id=field==='confidence'?'review_confidence':field==='evidence'?'review_evidence':'reviewer',el=document.getElementById(id);if(!el)return;var value=meta[field]!==undefined?meta[field]:field==='evidence'?(base.evidence_refs||[]).join(', '):base[field];if(field==='confidence'&&!value)value='not_assessed';el.value=value||'';});
  syncReview();updateChangeSummary();
}
var MANUAL_CORRECTED_ADJUDICATION=null;
function mark(v){
  if(!['pending','agreed','corrected','excluded','needs_review'].includes(v))return false;
  if(v!=='corrected'&&(Object.keys(modifiedEndpoints()).length||Object.keys(featureEditValues()).length)){showReviewStatus('接受、剔除或待复核不能同时携带内容修正；请选择“确认修正”或先恢复初始值。',true);return false;}
  MANUAL_CORRECTED_ADJUDICATION=v==='corrected'?{explicit:true,source:'manual_mark',verdict:'corrected',adjudicated_at:new Date().toISOString()}:null;
  var ok=storageSet(verdictKey(),v);ok=save()&&ok;syncReview();updateChangeSummary();
  if(v==='corrected'&&directWritebackAvailable())return submitDirectCorrection();
  if(ok)showReviewStatus(directWritebackAvailable()?'已保存当前裁定草稿；导出前请核对变更预览。':'草稿已保存；通过本地写回服务打开卡片后可一键写回。',false);return ok;
}
function save(){
  var note=document.getElementById('note'),ok=true;
  if(note)ok=storageSet(noteKey(),note.value)&&ok;
  ok=storageSet(reviewMetaKey(),JSON.stringify(reviewFieldValues()))&&ok;
  ok=saveEnds()&&ok;ok=saveFeatureEdits()&&ok;ok=saveFeatureAdjudications()&&ok;ok=saveNewFeatures()&&ok;ok=saveTaxonomyEdits()&&ok;ok=savePendingDeletions()&&ok;
  if(ok)showReviewStatus('裁定草稿、备注、语义和端点已保存在此浏览器。',false);
  syncReview();updateChangeSummary();return ok;
}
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
  var out={};Object.keys(CENTER_EDITS).forEach(function(uid){var edit=CENTER_EDITS[uid],h=HANDLES[uid];if(!h||NEW_FEATURES[uid]||!centerEditEligible(uid))return;if(edit.before===BASE_CENTERS[uid]&&edit.after===h.wl&&edit.before!==edit.after)out[uid]={before:edit.before,after:edit.after};});return out;
}
function loadCenterEdits(){
  var raw=storageGet(centerKey());if(!raw)return;var saved;try{saved=JSON.parse(raw)||{};}catch(e){showReviewStatus('中心自适应草稿无法解析，未恢复。',true);return;}
  var stale=0;Object.keys(saved).forEach(function(uid){var edit=saved[uid];if(!centerEditEligible(uid))return;var before=BASE_CENTERS[uid];if(before===edit.before){HANDLES[uid].wl=edit.after;CENTER_EDITS[uid]={before:edit.before,after:edit.after};updateStatedCenterDisplay(uid);}else if(before!==edit.after)stale++;});if(stale)showReviewStatus('有 '+stale+' 条中心自适应草稿基于旧版本，未应用。',true);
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
  input('taxonomy-origin','原生成因（|分隔）',tax.origin_classes.join('|'),'1st OH overtone');input('taxonomy-clark-origin','Clark规范成因',tax.clark_origin_classes.join('|'),'overtone');cell.appendChild(editor);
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
  var waveCell=cell(),wave=document.createElement('input');wave.type='number';wave.step='any';wave.className='new-feature-wave';wave.value=record.wavelength===null?'':record.wavelength;wave.setAttribute('aria-label',uid+' 新特征中心波长');wave.addEventListener('input',function(){syncNewFeature(uid);updateChangeSummary();});waveCell.appendChild(wave);
  var typeCell=cell(),type=document.createElement('select');type.className='new-feature-type';[['band','band（独立带）'],['feature_region','feature_region（区域）'],['peak','peak（反射峰）']].forEach(function(pair){var option=document.createElement('option');option.value=pair[0];option.textContent=pair[1];type.appendChild(option);});type.value=record.feature_type;type.addEventListener('change',function(){syncNewFeature(uid);updateNewFeatureRole(uid);updateChangeSummary();});typeCell.appendChild(type);
  var roleCell=cell();roleCell.className='new-feature-role';
  var sentenceCell=cell();document.querySelectorAll('.sent[data-s]').forEach(function(element){var sentence={id:element.dataset.s};var label=document.createElement('label');label.className='new-feature-sentence';var input=document.createElement('input');input.type='checkbox';input.dataset.newSentence=uid;input.value=sentence.id;input.checked=(record.sentence_ids||[]).includes(sentence.id);input.addEventListener('change',function(){syncNewFeature(uid);updateChangeSummary();});label.appendChild(input);label.appendChild(document.createTextNode(sentence.id));sentenceCell.appendChild(label);});
  var semanticCell=cell(),semantic=document.createElement('span');semantic.className='semantic-text';semantic.contentEditable='plaintext-only';semantic.spellcheck=false;semantic.dataset.placeholder='填写新特征的诊断意义（必填）';semantic.textContent=record.semantic||'';semanticCell.appendChild(semantic);
  var computedCell=cell(),computed=document.createElement('span');computed.className='computed-text derived-readonly';computed.textContent='geometry_unresolved';computedCell.appendChild(computed);
  var geometryCell=cell(),geometry=document.createElement('div');geometry.className='new-feature-geometry';
  ['left','right'].forEach(function(side){var input=document.createElement('input');input.type='number';input.step='any';input.className='new-feature-'+side;input.placeholder=side==='left'?'L µm':'R µm';input.setAttribute('aria-label',uid+(side==='left'?' 左端点':' 右端点'));var value=record.interval?record.interval[side==='left'?0:1]:'';input.value=value===undefined?'':value;input.addEventListener('input',function(){syncNewFeature(uid);updateChangeSummary();});geometry.appendChild(input);});
  var curve=document.createElement('select');curve.className='new-feature-curve';curve.setAttribute('aria-label',uid+' 官方参考曲线');SPECTRA.forEach(function(c,index){if(!c.record)return;var option=document.createElement('option');option.value=String(index);option.textContent=seriesName(index);option.title=c.record;curve.appendChild(option);});curve.value=String(record.curve||0);curve.addEventListener('change',function(){var previous=HANDLES[uid],next=+curve.value,c=SPECTRA[next];if(previous&&c&&(previous.L<c.x[0]||previous.R>c.x[c.x.length-1])){curve.value=String(previous.curve);showReviewStatus(uid+' 当前端点超出所选曲线覆盖范围。',true);return;}record.curve=next;if(previous){previous.curve=next;updateSeg(uid);saveEnds();}saveNewFeatures();updateChangeSummary();});geometry.appendChild(curve);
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
  var style=document.createElement('style');style.textContent='.card-navigation{margin:10px 0 0;padding:10px 12px;background:#fcfcfb;border:1px solid #e1e0d9;border-radius:8px}.card-navigation-top{display:flex;gap:7px;align-items:center;flex-wrap:wrap}.card-navigation-position{color:#52514e;font-size:12px}.card-navigation-top select{min-width:220px;max-width:100%;flex:1 1 260px}.card-navigation a{color:#184f95}.card-navigation details{margin-top:8px}.card-navigation summary{cursor:pointer;font-weight:600}.card-index-controls{display:flex;gap:6px;flex-wrap:wrap;margin:8px 0}.card-index-controls input{flex:1 1 220px;min-height:30px}.card-index-controls select{max-width:210px;min-height:30px}.card-index-count{font-size:12px;color:#52514e;margin:4px 0}.card-index-results{display:grid;gap:4px;max-height:320px;overflow:auto;padding-right:3px}.card-index-row{display:flex;flex-direction:column;align-items:flex-start;text-align:left;padding:5px 8px;border:1px solid #e1e0d9;border-radius:5px;background:#fff}.card-index-row small{color:#52514e}.card-index-row.current{background:#eef4fb;border-left:3px solid #184f95;opacity:1}.card-index-row:not(.current):hover{background:#f2f6ff}@media(max-width:700px){.card-navigation-top select{flex-basis:100%}.card-index-controls select{max-width:100%;flex:1 1 140px}}';document.head.appendChild(style);setupWorkspaceLayout();
}
function setupModernLayout(){
  if(!document.querySelector('meta[name="viewport"]')){var meta=document.createElement('meta');meta.name='viewport';meta.content='width=device-width,initial-scale=1';document.head.appendChild(meta);}
  document.querySelectorAll('table').forEach(function(table){if(table.parentNode.classList&&table.parentNode.classList.contains('table-scroll'))return;var wrap=document.createElement('div');wrap.className='table-scroll';wrap.tabIndex=0;wrap.setAttribute('role','region');wrap.setAttribute('aria-label','特征语义表，可横向滚动');table.parentNode.insertBefore(wrap,table);wrap.appendChild(table);});
  var actions=document.querySelector('.vb')?document.querySelector('.vb').parentNode:null;if(actions)actions.classList.add('review-actions');
  if(specEl){specEl.setAttribute('width','100%');specEl.removeAttribute('height');}
  var style=document.createElement('style');style.id='modern-card-layout';style.textContent='body{max-width:1440px;margin:0 auto!important;padding:18px!important;background:#f9f9f7;color:#0b0b0b;font-family:system-ui,-apple-system,"Segoe UI",sans-serif!important;font-size:13px;line-height:1.5}.card-document>h2{font-size:21px;line-height:1.3;margin:0;padding:16px 18px;background:#fcfcfb;border:1px solid rgba(11,11,11,.1);border-radius:10px 10px 0 0}.card-document>h2+div{padding:10px 18px;background:#fcfcfb;border:1px solid rgba(11,11,11,.1);border-top:0;border-radius:0 0 10px 10px;color:#52514e}h3{font-size:15px;margin:16px 0 8px}hr{border:0;border-top:1px solid #e1e0d9;margin:22px 0}button{min-height:32px;padding:4px 10px;border:1px solid #c3c2b7;border-radius:6px;background:#fcfcfb;color:#0b0b0b;cursor:pointer}button:hover{background:#f0efec}button:disabled{cursor:not-allowed;opacity:.5}.chart-toolbar{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin:8px 0}.chart-toolbar button{min-width:36px}#spec{display:block;width:100%;max-width:960px;height:auto;border:1px solid #e1e0d9!important;border-radius:8px;background:#fcfcfb}.sent{padding:9px 11px;margin:6px 0;background:#fcfcfb;border:1px solid #e1e0d9;border-left:3px solid #c3c2b7;border-radius:6px}.sent.hl{background:#fff3cd}.table-scroll{max-width:100%;overflow:auto;border:1px solid #e1e0d9;border-radius:8px;background:#fcfcfb}.table-scroll table{border-collapse:separate;border-spacing:0;min-width:980px}.table-scroll th{position:sticky;top:0;z-index:2;background:#f0efec;font-weight:600}.table-scroll th,.table-scroll td{padding:8px 9px;border:0;border-right:1px solid #e1e0d9;border-bottom:1px solid #e1e0d9;vertical-align:top;line-height:1.5}.table-scroll tr:last-child td{border-bottom:0}.table-scroll td:nth-child(5){min-width:310px}.table-scroll td:nth-child(6){min-width:260px}.table-scroll td:nth-child(7){min-width:220px}.table-scroll tr[data-fk].hl{background:#fff8e1}.fingerprint-json{max-width:520px;max-height:220px;border-radius:5px}.review-actions{position:sticky;bottom:0;z-index:10;display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:14px;padding:12px!important;background:#fcfcfb;border:1px solid rgba(11,11,11,.12);border-radius:9px;box-shadow:0 4px 18px rgba(0,0,0,.08)}.review-actions .vb[data-verdict=corrected]{background:#184f95;border-color:#184f95;color:#fff;font-weight:600}.review-status{padding:6px 8px;border-radius:5px;background:#f0efec}.review-status.warn{background:#fff3cd}.endpoint-editor{margin-top:4px}.endpoint-input{min-height:28px;border:1px solid #c3c2b7;border-radius:4px;background:#fcfcfb}.series-legend{padding:5px 0}.change-summary{border-radius:5px}@media(max-width:700px){body{padding:8px!important}.card-document>h2{font-size:17px;padding:12px}.card-document>h2+div{padding:10px 12px}.table-scroll table{min-width:900px}.review-actions{padding:9px!important}.review-actions button{flex:1 1 auto}.endpoint-editor{margin-left:0}}@media print{body{max-width:none;background:#fff;padding:0!important}.review-actions,.chart-toolbar,button{display:none!important}.table-scroll{overflow:visible}.table-scroll table{min-width:0;font-size:10px}#spec{max-width:100%}}';document.head.appendChild(style);
  var baseline=document.createElement('style');baseline.textContent='.card-document,.card-navigation{font-variant-numeric:tabular-nums}.card-document>h2{text-wrap:balance}.sent,.table-scroll td,.card-index-row{text-wrap:pretty}.card-index-empty{display:flex;flex-direction:column;gap:8px;padding:12px;border:1px dashed #c3c2b7;border-radius:6px;color:#52514e}.card-index-empty button{align-self:flex-start}.review-actions{bottom:env(safe-area-inset-bottom);padding-bottom:max(12px,env(safe-area-inset-bottom))!important}@media(max-width:900px){.card-index-sidebar{top:max(12px,env(safe-area-inset-top))}}';document.head.appendChild(baseline);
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
});
