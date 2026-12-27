'use strict';
const $=id=>document.getElementById(id), canvas=$('photo'), ctx=canvas.getContext('2d');
const make=(tag,text)=>{const e=document.createElement(tag); e.textContent=text;return e};
const button=(text,fn)=>{const b=make('button',text);b.onclick=fn;return b};
const imgURL=s=>'/image/'+s;
function loadPhoto(path){
  return new Promise((resolve,reject)=>{
    const i=new Image(); i.onload=()=>resolve(i);
    i.onerror=()=>reject(Error('无法读取本机图像，请确认项目或重新打开灯箱。')); i.src=imgURL(path);
  });
}
async function api(path,body,auth){
  const headers=auth?{Authorization:'Bearer '+auth}:{};
  const r=await fetch('/'+path,body?{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
  if(r.status===403)throw Error('会话已失效，请从启动入口重新打开灯箱。');
  const d=await r.json();if(!r.ok)throw Error(d.message||'请求失败，请刷新。');return d;
}
let state,tab='browse',mode='line',view=null,photo,left,mask,baseMask,zoom=1,x=0,y=0;
let autoFit=true,sideBySide=false;
const qcLabel={pass:'通过',warn:'需复核',fail:'未通过',unknown:'待核查'};
let strokes=[],drag=null,drawVersion,serial=0,loading=false,busy=false,framesKey='',lastNotice='',imgKey='',pair=null;
function note(msg,warning=false){$('note').textContent=msg;$('note').className=warning?'warn':''}
function fail(e){note(e.message,true)}
async function act(op,params={},version=state.state_version){
  if(busy)return;
  busy=true;note(op==='select'?'正在解码参考帧并预检边界…':'正在同步…');
  try{
    const res=await api('action',{op,state_version:version,...params});
    if(['manual','all_sky','select'].includes(op)){strokes=[];framesKey='';imgKey='';}
    if(op==='select')tab='paint';
    if(op==='viewing_revision_id'){tab='browse';pair=null}
    note(res.message);
  }catch(e){fail(e)}
  finally{busy=false; await refresh()}
}
function fit(){
  if(!photo)return;
  autoFit=true;
  zoom=Math.min(canvas.width/photo.width,canvas.height/photo.height);
  x=(canvas.width-photo.width*zoom)/2;y=(canvas.height-photo.height*zoom)/2;draw();
}
function focusAt(z,cx=canvas.width/2,cy=canvas.height/2){
  autoFit=false;
  x=cx-(cx-x)*z/zoom;y=cy-(cy-y)*z/zoom;zoom=z;draw()
}
function wipeBounds(){
  if(!left||sideBySide)return null;
  const start=Math.max(0,x),end=Math.min(canvas.width,x+photo.width*zoom);
  const top=Math.max(0,y),bottom=Math.min(canvas.height,y+photo.height*zoom);
  if(end<=start||bottom<=top)return null;
  return {start,end,top,bottom,cut:start+(end-start)*Number($('wipe').value)/100};
}
function draw(){
  const w=canvas.width,h=canvas.height;ctx.clearRect(0,0,w,h);if(!photo)return;
  if(sideBySide){
    ctx.imageSmoothingEnabled=true;
    [left,photo].forEach((im,i)=>{
      const z=Math.min(w/2/im.width,h/im.height);
      ctx.drawImage(im,i*w/2+(w/2-im.width*z)/2,(h-im.height*z)/2,im.width*z,im.height*z);
    });
    $('zoom').textContent='各自适应';
    return;
  }
  const layer=im=>ctx.drawImage(im,x,y,photo.width*zoom,photo.height*zoom);
  ctx.imageSmoothingEnabled=zoom<1;layer(photo);
  const bounds=wipeBounds();
  if(bounds){
    const {cut,top,bottom}=bounds;
    ctx.save();ctx.beginPath();ctx.rect(0,0,cut,h);ctx.clip();layer(left);ctx.restore();
    ctx.fillStyle='#fff';ctx.fillRect(cut-.75*devicePixelRatio,top,1.5*devicePixelRatio,bottom-top);
  }
  if(tab==='paint' && mask){ctx.globalAlpha=$('opacity').value/100;layer(mask);ctx.globalAlpha=1}
  $('zoom').textContent=Math.round(zoom*100)+'%';
}
new ResizeObserver(()=>{
  const w=canvas.width,h=canvas.height;
  canvas.width=Math.max(1,Math.round(canvas.clientWidth*devicePixelRatio));
  canvas.height=Math.max(1,Math.round(canvas.clientHeight*devicePixelRatio));
  if(autoFit)fit();
  else{x+=(canvas.width-w)/2;y+=(canvas.height-h)/2;draw()}
}).observe($('stage'));
$('fit').onclick=fit;$('actual').onclick=()=>focusAt(1);$('wipe').oninput=$('opacity').oninput=draw;
function coord(e){const r=canvas.getBoundingClientRect();return [(e.clientX-r.left)*canvas.width/r.width,(e.clientY-r.top)*canvas.height/r.height]}
const macPad=/Mac/.test(globalThis.navigator?.platform||'');
const limitZoom=z=>Math.min(8,Math.max(.02,z));
let pinch=null;
canvas.onwheel=e=>{
  if(!photo||sideBySide)return;
  e.preventDefault();
  if(drag||pinch)return;
  if(macPad&&!e.ctrlKey&&!e.altKey&&e.deltaMode===0){
    // Wheel deltas are CSS pixels, while drawing uses backing pixels.
    if(autoFit)return;
    const rect=canvas.getBoundingClientRect();
    x-=e.deltaX*canvas.width/rect.width;y-=e.deltaY*canvas.height/rect.height;
    draw();return;
  }
  if(e.deltaY)focusAt(limitZoom(zoom*(e.ctrlKey?Math.exp(-e.deltaY*.01):e.deltaY<0?1.2:1/1.2)),...coord(e));
};
if(macPad){
  $('zoom').title='放大后双指滚动平移，捏合或按住 Option 滚动缩放';
  canvas.addEventListener('gesturestart',e=>{
    if(!photo||sideBySide||drag)return;
    e.preventDefault();pinch={start:zoom,anchor:coord(e),image:photo};
  },{passive:false});
  canvas.addEventListener('gesturechange',e=>{
    if(!pinch||pinch.image!==photo||sideBySide)return;
    e.preventDefault();
    if(Number.isFinite(e.scale)&&e.scale>0)focusAt(limitZoom(pinch.start*e.scale),...pinch.anchor);
  },{passive:false});
  const end=()=>{pinch=null};
  window.addEventListener('gestureend',end);
  window.addEventListener('blur',end);
}
function mark(g,s){
  const pts=s.points;
  g.save();g.fillStyle=g.strokeStyle='#f39460';g.lineCap=g.lineJoin='round';g.lineWidth=s.size;
  if(s.mode==='erase')g.globalCompositeOperation='destination-out';
  g.beginPath();g.moveTo(...pts[0]);for(const p of pts)g.lineTo(...p);
  if(s.mode==='line' && pts.length>1){
    const end=pts.at(-1)[0]>=pts[0][0]?photo.width:0;
    g.lineTo(end,pts.at(-1)[1]);g.lineTo(end,photo.height);g.lineTo(photo.width-end,photo.height);
    g.lineTo(photo.width-end,pts[0][1]);g.closePath();g.fill();
  }else{g.stroke();g.beginPath();g.arc(...pts[0],s.size/2,0,Math.PI*2);g.fill()}
  g.restore();
}
function redrawMask(){
  if(!mask)return;
  const g=mask.getContext('2d');g.clearRect(0,0,mask.width,mask.height);
  if(baseMask && !strokes.some(s=>s.mode==='line'))g.drawImage(baseMask,0,0);
  for(const s of strokes)mark(g,s);draw();
}
function point(e){
  const [a,b]=coord(e);
  return [Math.min(photo.width-1,Math.max(0,Math.round((a-x)/zoom))),Math.min(photo.height-1,Math.max(0,Math.round((b-y)/zoom)))];
}
canvas.onpointerdown=e=>{
  if(!photo||drag||busy||sideBySide)return;
  e.preventDefault();
  const [a,b]=coord(e);
  const bounds=wipeBounds();
  const wipe=bounds&&e.button===0&&!e.shiftKey&&Math.abs(a-bounds.cut)<=8*devicePixelRatio&&b>=bounds.top&&b<=bounds.bottom;
  const pen=tab==='paint'&&mode!=='move'&&!e.shiftKey&&e.button===0;
  if(pen){
    if(!mask||a<x||b<y||a>=x+photo.width*zoom||b>=y+photo.height*zoom)return;
    if(!strokes.length)drawVersion=state.state_version;
    strokes.push({mode,size:Number($('size').value),points:[point(e)]});redrawMask();
  }
  drag={pen,wipe,a,b};canvas.setPointerCapture(e.pointerId);
};
canvas.onpointermove=e=>{
  if(!drag)return;
  const [a,b]=coord(e);
  if(drag.wipe){
    const bounds=wipeBounds();
    if(bounds){
      $('wipe').value=Math.min(100,Math.max(0,100*(a-bounds.start)/(bounds.end-bounds.start)));
      draw();
    }
  }else if(drag.pen){
    const pts=strokes.at(-1).points,p=point(e),prev=pts.at(-1);
    if(prev[0]!==p[0]||prev[1]!==p[1]){pts.push(p);redrawMask()}
  }else{autoFit=false;x+=a-drag.a;y+=b-drag.b;draw()}
  drag.a=a;drag.b=b;
};
canvas.onlostpointercapture=()=>{if(drag?.pen && strokes.at(-1)?.mode==='line'&&strokes.at(-1).points.length<2){strokes.pop();redrawMask()}drag=null};
function setMode(m){
  mode=m;
  document.querySelectorAll('[data-mode]').forEach(b=>b.classList.toggle('active',b.dataset.mode===m));
  canvas.style.cursor=sideBySide?'default':tab==='paint'&&m!=='move'?'crosshair':'grab';
}
document.querySelectorAll('[data-mode]').forEach(b=>b.onclick=()=>setMode(b.dataset.mode));
$('undo').onclick=()=>{strokes.pop();redrawMask()};
$('reset').onclick=()=>{strokes=[];redrawMask()};
$('save').onclick=()=>{
  if(!strokes.length)return note('请先画地平线或涂地景。自动边界无需另存。',true);
  act('manual',{strokes},drawVersion);
};
$('sky').onclick=()=>{if(confirm('确认整个画面都没有山脊、树梢、建筑或电线？'))act('all_sky')};
$('like').onclick=()=>view&&act('preferred_revision_id',{rev:view.revision_id===state.preferred_revision_id?null:view.revision_id});
$('compare').onchange=()=>{pair=null;show()};
for(const t of ['pick','browse','paint'])$(t).onclick=()=>{
  if(!state)return;
  if(tab==='paint'&&t!==tab&&strokes.length&&!confirm('放弃尚未保存的笔迹？'))return;
  strokes=[];pair=null;tab=t;imgKey='';show();
};
async function sheet(){
  const s=state, key=s.scan+':'+s.state_version;
  if(framesKey===key)return;
  const data=await api('frames');
  if(data.scan!==state.scan || state.state_version!==s.state_version)return;
  framesKey=key;
  const root=$('groups');root.replaceChildren();
  if(!data.groups.length)root.textContent='请先在对话中说「看看哪些照片能一起堆，先别出图」。';
  data.groups.forEach((group,n)=>{
    const card=make('article',''), title=make('div',''),tiles=make('div',''), count=make('span','');
    title.className='heading';tiles.className='tiles';
    const picked=group.plan&&s.selection.plan_id===group.plan;
    const selected=new Set(picked?s.selection.effective_ids:group.recommended);
    const recommended=new Set(group.recommended);
    const submit=button('确认选组并检查边界',()=>act('select',{plan_id:group.plan,
      include_ids:[...selected].filter(k=>!recommended.has(k)),exclude_ids:[...recommended].filter(k=>!selected.has(k))},s.state_version));
    submit.className='primary';
    function update(){count.textContent='已选 '+selected.size+' / '+group.frames.length+' 张';submit.disabled=!group.plan||selected.size<3}
    title.append(make('strong',(picked?'✓ ':'')+'构图 '+(n+1)),count,submit);
    card.append(title,make('p',group.reasons.join(' · ')),tiles);root.append(card);
    group.frames.forEach((f,i)=>{
      const label=make('label',''), c=make('input','');
      c.type='checkbox';c.checked=selected.has(f.id);c.disabled=!group.plan;
      c.onchange=()=>{c.checked?selected.add(f.id):selected.delete(f.id);update()};
      if(f.thumbnail){const img=new Image();img.loading='lazy';img.src=imgURL(data.scan+'/'+f.id+'.jpg');label.append(img)}
      label.append(c,' '+(i+1)+' · '+(f.flags.join('、')||f.decision));tiles.append(label);
    });update()
  });
}
function versions(){
  const root=$('versions'), s=state;
  const key=s.state_version+'-'+view?.revision_id;
  if(root.dataset.key===key)return;
  root.dataset.key=key;root.replaceChildren();
  s.versions.forEach((v,i)=>{
    const r=v.revision_id, b=button('V'+(i+1)+(s.heads.some(h=>h.revision_id===r)?' · 当前':'')+(s.preferred_revision_id===r?' ★':''),()=>act('viewing_revision_id',{rev:r},s.state_version));
    const thumb=new Image();thumb.loading='lazy';thumb.src='/thumb/'+v.job;b.prepend(thumb);
    b.classList.toggle('active',view===v);root.append(b);
    if(view===v)b.scrollIntoView({block:'nearest',inline:'nearest'});
  })
}
function spots(points){
  const root=$('spots');root.replaceChildren();
  for(const pt of points){
    const label={star:'亮星',center:'中心',horizon:'接缝',weakest:'弱覆盖',dark:'暗部'}[pt.file.split('.')[0]];
    if(label)root.append(button(label,()=>{autoFit=false;zoom=1;x=canvas.width/2-pt.x-pt.width/2;y=canvas.height/2-pt.y-pt.height/2;draw()}))
  }
}
async function show(){
  const s=state;
  for(const id of ['browse','pick','paint'])$(id).classList.toggle('active',tab===id);
  $('viewer').hidden=tab==='pick';$('sheet').hidden=tab!=='pick';
  if(tab==='pick'){await sheet();return}
  const edit=tab==='paint', sel=s.selection;
  $('versions').hidden=$('review').hidden=edit;$('drawing').hidden=!edit;
  view=s.versions.find(v=>v.revision_id===s.viewing_revision_id)||
    s.versions.findLast(v=>s.heads.some(h=>h.revision_id===v.revision_id))||s.versions.at(-1);
  versions();
  const preview=!edit&&s.preview;
  const duo=!edit&&!preview&&pair;
  sideBySide=duo?.aligned===false;
  setMode(mode);
  $('pair').hidden=!duo;
  if(duo)$('compare').value='pair';
  else if($('compare').value==='pair')$('compare').value='single';
  const original=$('compare').value==='original', prior=s.versions.find(v=>v.revision_id===view?.parent_id);
  $('compare').disabled=!!(preview||!view);
  $('like').disabled=!!(duo||preview||!view);
  const preferred=!!view&&!duo&&!preview&&view.revision_id===s.preferred_revision_id;
  $('like').textContent=preferred?'★ 已标为偏好':'☆ 标为偏好';
  $('like').title=preferred?'点击取消偏好':'标为偏好';
  $('like').classList.toggle('active',preferred);
  $('like').setAttribute('aria-pressed',String(preferred));
  $('compare').options[2].disabled=!prior;
  if(!prior&&$('compare').value==='previous')$('compare').value='single';
  const path=edit?s.canvas&&s.canvas+'/reference.jpg':preview?s.preview+'/preview.jpg':duo?pair.job+'/right.jpg':view&&view.job+'/current.jpg';
  const other=edit||preview?null:duo?pair.job+'/left.jpg':original&&view?view.job+'/original.jpg':
    $('compare').value==='previous'&&prior?prior.job+'/current.jpg':null;
  const key=[tab,path,other,edit&&sel.mask_id,edit&&sel.boundary].join('|');
  $('hint').textContent=({auto:'已自动识别，可直接回到对话出图。',manual:'已登记手工蒙版。',required:'请标注边界后再出图。',all_sky:'已确认纯天空。'}[sel.boundary]||'先在选片中确认一组。')+
    ' 橙色为保护地景。沿山脊横画一条线会填满下方，两端延伸至画框。画线会替换原边界。按住 Shift 拖动可平移。';
  $('save').disabled=$('sky').disabled=!s.canvas;
  if(key===imgKey)return;
  imgKey=key;const seq=++serial;
  const keepView=!autoFit&&photo&&photo.getAttribute('src')===imgURL(path);
  photo=left=mask=baseMask=null;drag=null;draw();spots([]);
  $('split').hidden=!other||sideBySide;$('wipe').disabled=sideBySide;$('tag').hidden=!preview;
  $('tag').textContent='预览中 · 全尺寸质检完成后定版';
  $('actual').disabled=!!preview||sideBySide;$('fit').disabled=sideBySide;$('caption').textContent='';
  $('empty').textContent=path?'读取图像…':edit?'先在选片页确认一组照片':'暂无成片 · 在对话中选择构图并生成自然版';
  if(!path)return;
  try{
    const [im,second]=await Promise.all([loadPhoto(path),other?loadPhoto(other):null]);
    if(seq!==serial)return;
    if(edit){
      const base=sel.mask_id?sel.mask_id+'.png':sel.boundary==='auto'?s.canvas+'/support.png':null;
      if(base){
        const source=await loadPhoto(base);if(seq!==serial)return;
        baseMask=document.createElement('canvas');baseMask.width=im.width;baseMask.height=im.height;
        const g=baseMask.getContext('2d');g.drawImage(source,0,0);
        const px=g.getImageData(0,0,im.width,im.height);
        for(let i=0;i<px.data.length;i+=4){px.data[i+3]=px.data[i]<128?255:0;px.data[i]=243;px.data[i+1]=148;px.data[i+2]=96}
        g.putImageData(px,0,0)
      }
      mask=document.createElement('canvas');mask.width=im.width;mask.height=im.height;strokes=[];
    }
    photo=im;left=second;
    $('empty').textContent='';
    $('caption').textContent=sideBySide?'不同母版 · 仅并排对比':
      (edit?'校正参考帧':preview?'快速预览':duo?'指定版本对比':'V'+(s.versions.indexOf(view)+1)+' · '+(qcLabel[view.qc]||'待核查'))+
      '　'+im.width+' × '+im.height+(other?'　左侧'+(duo?'对照版':original?'原片':'上版'):'');
    if(keepView)draw();else fit();
    if(edit)redrawMask();
    if(!edit&&!preview&&!duo){
      const r=await fetch(imgURL(view.job+'/crops.json'));if(r.ok){const data=await r.json();if(seq===serial)spots(data)}
    }
  }catch(e){if(seq===serial){imgKey='';$('empty').textContent=e.message}}
}
const stageName={start:'启动',verify:'核对素材',registration:'星点配准',pilot:'堆栈',layers:'准备图层',preview:'预览中',review:'质检与保存',reference:'检查参考帧',horizon:'核对地景',queued:'已排队',manifest:'整理分组',diagnostic:'检查配准'};
async function refresh(){
  if(loading||busy)return;
  loading=true;
  try{
    const s=await api('state');if(busy)return;
    const old=state;state=s;
    if(!old)tab=s.selection.boundary==='required'?'paint':s.versions.length?'browse':s.canvas?'paint':'pick';
    $('connection').textContent='● 本机';$('project').textContent=s.project_name;
    const gb=x=>(x/1073741824).toFixed(1)+' GiB';
    $('disk').textContent='项目 '+gb(s.disk.used)+' · 剩余 '+gb(s.disk.free)+(s.disk.low?'　低于建议值，请检查工作盘':'');
    $('disk').title=$('estimate').textContent=s.disk.estimate;
    $('estimate').className=s.disk.low?'warn':'';
    $('disk').className=s.disk.low?'warn':'';
    $('tasks').replaceChildren();
    for(const t of s.tasks){
      const p=make('progress','');if(t.total){p.max=t.total;p.value=t.done}
      const b=button(t.cancel_requested?'取消中':'取消',()=>act('cancel',{job_id:t.job_id}));b.disabled=t.cancel_requested;
      $('tasks').append(stageName[t.stage]||t.stage||'处理中',p,t.total?t.done+'/'+t.total:'',b)
    }
    const last=s.last;
    const summary=last?.summary||'项目已就绪，在 AI 客户端中开始扫描。';
    $('message').textContent=last?.tool==='scan_folder'?summary.split('工作盘建议')[0]:summary;
    if(last&&last.job!==lastNotice){
      lastNotice=last.job;
      if(old&&!strokes.length){
        pair=null;
        if(last.tool==='scan_folder'&&last.state==='succeeded')tab='pick';
        if(last.tool==='build_stack'&&s.selection.boundary==='required')tab='paint';
        if(['render_look','adjust_look','compare_versions'].includes(last.tool)&&last.state==='succeeded')tab='browse';
        if(last.tool==='compare_versions'&&last.state==='succeeded'){
          pair=last;
          $('wipe').value='50';
        }
        if(last.files.length)note('已导出至工作目录 / '+last.job+'　'+last.files.map(f=>f.split('/').at(-1)).join('、'));
      }
    }
    if(s.preview&&!strokes.length)tab='browse';
    if(old && old.preview && !s.preview && last?.state!=='succeeded')note('快速预览未定版，保留原版本。',true);
    if(strokes.length&&drawVersion!==s.state_version)note('项目状态已变化，请重新确认选择。旧笔迹不会自动提交。',true);
    await show()
  }catch(e){$('connection').textContent='连接异常';fail(e)}
  finally{loading=false}
}
async function boot(){
  const t=location.hash.slice(1);history.replaceState(null,'','/');
  if(t)await api('session',{},t);
  async function poll(){await refresh();setTimeout(poll,state?.tasks.length?650:1400)}
  poll()
}
boot().catch(fail);
