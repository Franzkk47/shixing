'use strict';
// Run the shipped viewer against a small canvas and deterministic polling responses.
const assert=require('node:assert/strict'), vm=require('node:vm');
const read=name=>require('node:fs').readFileSync(require('node:path').join(process.argv[2],name),'utf8');
const noop=()=>{};
function element(){
  return {dataset:{},style:{},classList:{toggle(k,v){this[k]=v}},setAttribute:noop,
    replaceChildren:noop,append:noop,prepend:noop,scrollIntoView:noop};
}
const ui=Object.fromEntries([...read('index.html').matchAll(/id="([^"]+)"/g)].map(m=>[m[1],element()]));
Object.assign(ui.compare,{value:'single',options:[{},{},{},ui.pair]});
const canvas=ui.photo;
let images=[],cut,resize,poll;
const ctx={clearRect(){images=[];cut=null},drawImage(im,...box){images.push([im.path,...box])},
  save:noop,beginPath:noop,rect(x,y,w){cut=w},clip:noop,restore:noop,fillRect:noop};
Object.assign(canvas,{clientWidth:1400,clientHeight:600,getContext:()=>ctx,setPointerCapture:noop,
  getBoundingClientRect:()=>({left:0,top:0,width:canvas.clientWidth,height:canvas.clientHeight})});
const state={project_name:'草原',versions:[{revision_id:'v1',job:'one',qc:'warn'}],state_version:0,
  selection:{},heads:[],tasks:[],disk:{used:0,free:1,low:true,estimate:'建议至少空余 5 GiB'}};
const actions=[];
const gestures={};
canvas.addEventListener=(key,fn)=>{gestures[key]=fn};
vm.runInNewContext(read('main.js'),{
  navigator:{platform:'MacIntel'},window:{addEventListener:canvas.addEventListener},
  devicePixelRatio:1,document:{getElementById:id=>ui[id],createElement:element,querySelectorAll:()=>[]},
  location:{hash:''},history:{replaceState:noop},setTimeout(fn){poll=fn},
  ResizeObserver:class{constructor(fn){resize=fn} observe(){resize()}},
  Image:class{
    set src(path){
      this.path=path;
      [this.width,this.height]=path.includes('cross/left')?[1200,800]:[800,1200];
      this.onload?.();
    }
    getAttribute(){return this.path}
  },
  async fetch(path,options){
    if(path==='/action'){
      const body=JSON.parse(options.body);
      actions.push(body);
      state.preferred_revision_id=body.rev;
      state.state_version++;
    }
    return {ok:true,json:async()=>path==='/state'?structuredClone(state):[]};
  }
});
const event=(clientX,clientY)=>({clientX,clientY,button:0,preventDefault:noop});
async function test(){
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(ui.project.textContent,'草原');
  assert.equal(ui.estimate.textContent,state.disk.estimate);
  assert.equal(ui.estimate.className,'warn');
  assert.match(ui.caption.textContent,/V1 · 需复核/);
  await ui.like.onclick();
  assert.equal(ui.like.classList.active,true);
  assert.equal(ui.like.textContent,'★ 已标为偏好');
  await ui.like.onclick();
  assert.deepEqual(actions.map(a=>a.rev),['v1',null]);
  assert.equal(ui.like.classList.active,false);

  ui.wipe.value='0';
  state.last={tool:'compare_versions',job:'same',state:'succeeded',aligned:true,files:[]};
  await poll();
  assert.equal(ui.compare.value,'pair');
  assert.equal(ui.pair.hidden,false);
  assert.equal(ui.wipe.value,'50');
  assert.equal(cut,700);
  // The portrait spans x=500..900. Drag the divider, then pan the image.
  canvas.onpointerdown(event(700,300));
  canvas.onpointermove(event(600,300));
  canvas.onlostpointercapture();
  assert.equal(Number(ui.wipe.value),25);
  assert.equal(cut,600);
  canvas.onpointerdown(event(800,300));
  canvas.onpointermove(event(1400,300));
  canvas.onlostpointercapture();
  assert.equal(cut,1175);
  await poll();
  assert.equal(Number(ui.wipe.value),25);
  ui.fit.onclick();
  ui.actual.onclick();
  canvas.onpointerdown(event(700,300));
  canvas.onpointermove(event(760,320));
  canvas.onlostpointercapture();
  canvas.clientHeight=500;
  resize();
  assert.deepEqual(images[0].slice(1),[360,-330,800,1200]);
  const wheel={...event(700,250),deltaMode:0,deltaX:15,deltaY:-10};
  canvas.onwheel(wheel);
  assert.deepEqual(images[0].slice(1),[345,-320,800,1200]);
  gestures.gesturestart(wheel);
  gestures.gesturechange({...wheel,scale:1.5});
  gestures.gestureend();
  assert.equal(ui.zoom.textContent,'150%');
  canvas.onwheel({...wheel,altKey:true});
  assert.equal(ui.zoom.textContent,'180%');
  ui.actual.onclick();

  state.last={...state.last,job:'cross',aligned:false};
  await poll();
  assert.equal(ui.split.hidden,true);
  assert.ok(ui.wipe.disabled&&ui.actual.disabled);
  assert.match(ui.caption.textContent,/不同母版 · 仅并排对比/);
  assert.deepEqual(images.map(im=>im[0]),['/image/cross/left.jpg','/image/cross/right.jpg']);
  assert.equal(images[0][3]/images[0][4],1.5);
  assert.ok(images[0][1]+images[0][3]<=700&&images[1][1]>=700);
  ui.compare.value='single';
  ui.compare.onchange();
  await new Promise(resolve=>setImmediate(resolve));
  assert.ok(ui.pair.hidden&&!ui.actual.disabled);
  assert.equal(images.length,1);
  ui.actual.onclick();
  ui.compare.value='original';
  ui.compare.onchange();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(ui.zoom.textContent,'100%');
  assert.equal(ui.split.hidden,false);
}
test().catch(e=>{console.error(e);process.exitCode=1});
