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
  clipHandlesToView(uid);
}
function clipHandlesToView(uid){
  /* Must run AFTER setFingerprintVisibility: that helper forces display:inline
     on every handle, which would otherwise resurrect out-of-view handles at
     their stale pixel positions ("ghost points" after zooming). */
  var h=HANDLES[uid];if(!h)return;
  ['L','R'].forEach(function(side){
    var el=document.getElementById('h-'+uid+'-'+side);if(!el)return;
    var w=h[side],y=yAt(h.curve,w);
    if(y===null||w<XV[0]||w>XV[1]||y<YV[0]||y>YV[1])el.setAttribute('display','none');
  });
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
