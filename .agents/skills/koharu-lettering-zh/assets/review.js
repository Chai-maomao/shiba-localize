/* Offline, page-coordinate proofreading. All notes and imported files are data. */
function mountKoharuReview(host){
 'use strict';
 const $=id=>document.getElementById('kr-'+id), root=document.getElementById('kr');
 const cfg=JSON.parse($('config').textContent), pages=cfg.pages, keys=new Map(pages.map((p,i)=>[p.viewId,i]));
 const labels={arrow:'箭头 · 待查',dashed:'虚线框 · 排版',solid:'实线框 · 大错'};
 const ink={arrow:'#0576de',dashed:'#ce7200',solid:'#df283d'};
 const hint={arrow:'拖向问题处，箭尖落在要检查的位置。也可直接点一下。',dashed:'拖出虚线框标排版。单击画面只让正在输入的虚线框批注失去焦点。',solid:'拖出实线框标大错。单击画面不会画框或切换标记。'};
 const before=typeof host.before==='string'?document.querySelector(host.before):host.before;
 if(!before)throw Error('标记工具找不到视图区');
 before.before(root);
 const node=(tag,text,cls)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e};
 const own=(obj,k)=>typeof k==='string'&&Object.hasOwn(obj,k),pad=n=>String(n).padStart(3,'0');
 const fmt=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const clip=(v,a,b)=>Math.min(Math.max(a,v),b);
 const pageOf=m=>pages[keys.get(m.viewId)],current=()=>pages[host.index()];
 const storageKey='koharu-review:1:'+cfg.bookId+':'+cfg.revision;
 const modes=[...root.querySelectorAll('.kr-modes button')], layers=new Map();
 let tool='browse', show=true, marks=[], undo=[], redo=[], selected='', gesture=null, lastIndex=-1, raf=0, timer=0;
 let writing='', filter='all', local=true, busy=false, lastStored=null, conflict=false;
 let scopeHere=false, pinSide='', pendingFocus='', pinFrame=0;
 const active=()=>marks.find(m=>m.id===selected);
 const boxTool=()=>tool==='dashed'||tool==='solid';
 function toast(s,ms=3200){$('toast').textContent=s;$('toast').hidden=false;clearTimeout(timer);timer=setTimeout(()=>$('toast').hidden=true,ms)}
 function warn(s){$('warning').textContent=s;$('warning').hidden=!s}
 function uid(){return 'm_'+Date.now().toString(36)+'_'+Array.from(crypto.getRandomValues(new Uint32Array(2)),v=>v.toString(36)).join('_')}
 function check(m,full=false){
  if(!m||!keys.has(m.viewId)||!own(labels,m.kind)||!own(cfg.sides,m.side)||typeof m.id!=='string'||!/^[a-zA-Z0-9_-]{1,90}$/.test(m.id)||
     typeof m.note!=='string'||m.note.length>cfg.maxNote||!Array.isArray(m.points)||m.points.length!==4||!m.points.every(Number.isInteger))return false;
  const p=pageOf(m),[x,y,u,v]=m.points,[l,t,w,h]=p.view;
  if(full&&(['page','pageId','source','final','imageId'].some(k=>p[k]!==m[k])||JSON.stringify(p.size)!==JSON.stringify(m.size)))return false;
  return x>=l&&u>=l&&y>=t&&v>=t&&x<l+w&&u<l+w&&y<t+h&&v<t+h&&
    (m.kind==='arrow'?x!==u||y!==v:x<u&&y<v);
 }
 const simple=({id,viewId,side,kind,points,note})=>({id,viewId,side,kind,points:points.slice(),note});
 function validated(arr,full){
  if(!Array.isArray(arr)||arr.length>cfg.limit||!arr.every(m=>check(m,full))||new Set(arr.map(m=>m.id)).size!==arr.length)
   throw Error('文件内有重复编号、无效条目或越界坐标，原标记未改动。');
  return arr.map(simple)
 }
 try{
  lastStored=localStorage.getItem(storageKey);
  if(lastStored!==null)marks=validated(JSON.parse(lastStored),false);
 }catch{local=false;warn('浏览器不允许保存，或已有数据无法读取。关闭前请导出标记。')}
 function save(){
  if(!local||conflict)return;
  try{
   const raw=JSON.stringify(marks);
   if(localStorage.getItem(storageKey)!==lastStored){
    conflict=true;warn('另一个标签页更改了标记。本页暂不覆盖，请先导出本页，再刷新并导入。');return
   }
   localStorage.setItem(storageKey,raw);lastStored=raw
  }catch{local=false;warn('本机存储不可用，请在关闭前导出标记。')}
 }
 window.addEventListener('storage',e=>{
  if(e.key!==storageKey||!local||e.newValue===lastStored)return;
  if(conflict||gesture||document.activeElement===$('note')||document.activeElement?.classList.contains('kr-comment')){
   conflict=true;warn('另一页更改了标记，已暂停自动保存。请导出本页后再刷新合并。');return
  }
  try{
   marks=validated(JSON.parse(e.newValue||'[]'),false);lastStored=e.newValue;undo=[];redo=[];selected='';update();
   if($('panel').open)renderList();toast('已同步另一标签页保存的标记')
  }catch{conflict=true;warn('无法读取另一个标签页的标记，请先导出本页。')}
 });
 const snapshot=()=>({marks,selected});
 function change(next,focus='',typing=false){
  if(!typing||!focus||writing!==focus){undo.push(snapshot());if(undo.length>100)undo.shift()}
  writing=typing?focus:'';redo=[];marks=next;selected=focus;show=true;save();update()
 }
 function timeStep(from,to){
  if(!from.length||gesture)return;
  to.push(snapshot());const past=from.pop();marks=past.marks;selected=past.selected;writing='';
  if(active()?.viewId!==current().viewId||tool==='browse')selected='';
  save();update()
 }
 function remove(){if(active()){change(marks.filter(m=>m.id!==selected));toast('已删除，可撤销',1800)}}
 function choose(k){
  if(!own(labels,k)&&k!=='browse')return;
  if(gesture)dropGesture();
  tool=k;selected='';writing='';if(k!=='browse')show=true;
  update();host.fit?.();refresh()
 }
 function update(){
  for(const b of modes)b.setAttribute('aria-pressed',String(b.dataset.k===tool));
  $('undo').disabled=!undo.length;$('redo').disabled=!redo.length;
  $('eye').setAttribute('aria-pressed',String(show));$('slash').style.display=show?'none':'';
  $('count').textContent=marks.length;$('count').classList.toggle('kr-has',!!marks.length);
  $('status').textContent=busy?'正在生成图文…':marks.length?(local&&!conflict?'已保存到本机':'请导出保存'):'';
  $('export').disabled=busy;$('more').disabled=busy;$('import').disabled=busy;
  const t=active(),editing=!!t&&t.viewId===current()?.viewId&&tool!=='browse';
  $('sub').hidden=tool==='browse';$('editor').hidden=!editing;$('help').hidden=editing;
  $('help').textContent=tool==='browse'?'':hint[tool]+(innerWidth>720?'　松手后可在旁边写批注，留空可继续画。按 Esc 返回浏览。':'');
  if(editing){
   $('pos').textContent=pad(pageOf(t).page)+' · '+cfg.sides[t.side]+'　#'+(marks.indexOf(t)+1);
   $('kind').value=t.kind;if($('note').value!==t.note)$('note').value=t.note
   $('editnote').textContent=t.note.trim()?'编辑批注':'写批注';
   $('inline').style.setProperty('--kr-accent',ink[t.kind])
  }else{$('inline').hidden=true;pendingFocus=''}
  queue()
 }
 function finish(){selected='';writing='';$('note').blur();update()}
 $('remove').onclick=remove;$('done').onclick=finish;$('tick').onclick=finish;
 $('editnote').onclick=()=>{if(!active())return;pendingFocus=selected;pinNote()};
 $('undo').onclick=()=>timeStep(undo,redo);$('redo').onclick=()=>timeStep(redo,undo);
 $('eye').onclick=()=>{show=!show;if(!show)choose('browse');else update()};
 for(const b of modes)b.onclick=()=>choose(tool===b.dataset.k?'browse':b.dataset.k);
 function editNote(id,value){
  const m=marks.find(t=>t.id===id);
  if(!m||m.note===value)return;
  if(writing!==id){undo.push(snapshot());if(undo.length>100)undo.shift()}
  writing=id;redo=[];marks=marks.map(t=>t===m?{...m,note:value}:t);
  save();update();
  if($('panel').open)listCounts()
 }
 $('note').oninput=()=>{if(active())editNote(selected,$('note').value)};
 $('note').onblur=()=>{writing=''};
 // Keep a click in the margins or the gutter consistent with a click on the image.
 before.addEventListener('pointerdown',e=>{
  if(!boxTool()||!e.isPrimary||e.button!==0||document.activeElement!==$('note')||active()?.kind==='dashed')return;
  if(!e.target.closest('a,button,input,select,textarea,label,summary,[contenteditable],[tabindex],[role="button"]'))e.preventDefault()
 });
 $('kind').onchange=()=>{
  const t=active();if(!t)return;
  const kind=$('kind').value;
  let points=t.points.slice();
  if(kind!=='arrow'){
   const [x,y,u,v]=points;
   points=rect(x,y,u,v);
   if(x===u||y===v){
    const [l,t,w,h]=pageOf(active()).view;
    if(x===u){points[0]=Math.max(l,x-Math.max(2,Math.round(w*.035)));points[2]=Math.min(l+w-1,x+Math.max(2,Math.round(w*.035)))}
    if(y===v){points[1]=Math.max(t,y-Math.max(2,Math.round(h*.035)));points[3]=Math.min(t+h-1,y+Math.max(2,Math.round(h*.035)))}
   }
  }
  tool=kind;change(marks.map(m=>m===t?{...t,kind,points}:m),selected)
 };
 function rect(x,y,u,v){return [Math.min(x,u),Math.min(y,v),Math.max(x,u),Math.max(y,v)]}
 function xy(points,view,W,H){
  const [x,y,u,v]=points,[l,t,w,h]=view;
  return [(x-l)*W/w,(y-t)*H/h,(u-l)*W/w,(v-t)*H/h]
 }
 function handles(m,p){
  const [x,y,u,v]=p;
  return m.kind==='arrow'?[[x,y],[u,v]]:[[x,y],[u,y],[u,v],[x,v]]
 }
 function shape(m,p,editable=false){
  const [x,y,u,v]=p,c=ink[m.kind],arrow=m.kind==='arrow';
  const dash=m.kind==='dashed'?' stroke-dasharray="6 4"':'';
  let d,head='';
  if(arrow){
   const len=Math.max(1,Math.hypot(u-x,v-y)),a=Math.min(len*.7,15),dx=(u-x)/len,dy=(v-y)/len;
   const X=u-a*dx,Y=v-a*dy;
   d='M'+x+' '+y+'L'+(u-.68*a*dx)+' '+(v-.68*a*dy);
   head='<path d="M'+u+' '+v+'L'+(X-a*.44*dy)+' '+(Y+a*.44*dx)+'L'+(X+a*.44*dy)+' '+(Y-a*.44*dx)+'Z" fill="'+c+'" stroke="white" stroke-width="1.2" stroke-linejoin="round"/>'
  }else d='M'+x+' '+y+'H'+u+'V'+v+'H'+x+'Z';
  const path='<path d="'+d+'" fill="none" stroke-linejoin="round" stroke-linecap="'+(dash?'butt':'round')+'" vector-effect="non-scaling-stroke"'+dash;
  const grip=editable?handles(m,p).map(([a,b])=>'<circle cx="'+a+'" cy="'+b+'" r="4.3" fill="white" stroke="'+c+'" stroke-width="2"/>').join(''):'';
  return path+' stroke="#fff" stroke-width="5.2"/>'+path+' stroke="'+c+'" stroke-width="'+(m.kind==='solid'?3.1:2.7)+'"/>'+head+grip;
 }

 function queue(){if(!raf)raf=requestAnimationFrame(refresh)}
 // Use the visible image rather than the whole page. Only the side the user
 // touched gets an editor. The other side remains unobstructed for comparison.
 function requestPin(){if(!pinFrame&&!$('editor').hidden)pinFrame=requestAnimationFrame(pinNote)}
 function pinNote(){
  pinFrame=0;
  const box=$('inline'),field=$('note'),m=active();
  if(!m||gesture?.mark||!show||$('editor').hidden||$('panel').open||m.viewId!==current()?.viewId){
   box.hidden=true;return
  }
  const vv=window.visualViewport;
  const minX=(vv?.offsetLeft||0)+6,maxX=(vv?.offsetLeft||0)+(vv?.width||innerWidth)-6;
  const minY=Math.max((vv?.offsetTop||0)+5,root.getBoundingClientRect().bottom+3);
  const maxY=(vv?.offsetTop||0)+(vv?.height||innerHeight)-5;
  const list=[];
  for(const o of layers.values()){
   const r=o.layer.getBoundingClientRect();
   if(!r.width||!r.height||!o.layer.isConnected)continue;
   const [x,y,u,v]=xy(m.points,pageOf(m).view,r.width,r.height);
   const area={left:minX,top:minY,right:maxX,bottom:maxY};
   for(let e=o.parent;e&&e!==document.body;e=e.parentElement){
    const style=getComputedStyle(e),b=e.getBoundingClientRect();
    if(/auto|scroll|hidden|clip/.test(style.overflowX)){area.left=Math.max(area.left,b.left+4);area.right=Math.min(area.right,b.right-4)}
    if(/auto|scroll|hidden|clip/.test(style.overflowY)){area.top=Math.max(area.top,b.top+4);area.bottom=Math.min(area.bottom,b.bottom-4)}
   }
   const [a,b,c,d]=rect(x+r.left,y+r.top,u+r.left,v+r.top);
   if(c<area.left||a>area.right||b>area.bottom||d<area.top)continue;
   list.push({a,b,c,d,anchorX:x+r.left,anchorY:y+r.top,area,side:o.side})
  }
  const target=list.find(it=>it.side===pinSide)||list.find(it=>it.side===m.side)||list[0];
  const wasTyping=document.activeElement===field;
  if(!target&&!wasTyping&&pendingFocus!==selected){box.hidden=true;return}
  box.hidden=false;
  const {a,b,c,d,anchorX,anchorY,area}=target||{a:minX,b:minY,c:maxX,d:minY,anchorX:minX,anchorY:minY,area:{left:minX,right:maxX,top:minY,bottom:maxY}};
  const width=clip(area.right-area.left,120,innerWidth<=520?197:218);
  box.style.width=width+'px';
  if(field._measured!==field.value||field._width!==width){
   const scroll=field.scrollTop;
   field.style.height='20px';field.style.height=clip(field.scrollHeight,20,88)+'px';
   field.scrollTop=scroll;field._measured=field.value;field._width=width
  }
  const W=box.offsetWidth,H=box.offsetHeight,gap=10;
  const center=m.kind==='arrow'?anchorX:(a+c)/2,mid=m.kind==='arrow'?anchorY:(b+d)/2;
  const below=[center-W/2,d+gap],above=[center-W/2,b-gap-H];
  let choices=[below,above,[c+gap,mid-H/2],[a-gap-W,mid-H/2]];
  if(m.kind==='arrow'&&anchorY===b)choices=[above,below,...choices.slice(2)];
  const minLeft=Math.max(minX,Math.min(area.left,maxX-W));
  const maxLeft=Math.max(minLeft,Math.min(maxX-W,area.right-W));
  const minTop=Math.max(minY,Math.min(area.top,maxY-H));
  const maxTop=Math.max(minTop,Math.min(maxY-H,area.bottom-H));
  const spots=choices.map(([x,y],k)=>{
   const L=clip(x,minLeft,maxLeft),T=clip(y,minTop,maxTop);
   const overlap=Math.max(0,Math.min(L+W,c+6)-Math.max(L,a-6))*Math.max(0,Math.min(T+H,d+6)-Math.max(T,b-6));
   return {L,T,score:overlap*100+Math.abs(x-L)+Math.abs(y-T)+k*20}
  });
  const best=spots.sort((p,q)=>p.score-q.score)[0];
  box.style.left=Math.round(best.L)+'px';box.style.top=Math.round(Math.max(3,Math.min(maxY-H,best.T)))+'px';
  if(pendingFocus===selected&&selected){
   pendingFocus='';field.focus({preventScroll:true});field.setSelectionRange(field.value.length,field.value.length)
  }
 }
 window.addEventListener('scroll',requestPin,{capture:true,passive:true});
 window.visualViewport?.addEventListener('resize',requestPin);
 window.visualViewport?.addEventListener('scroll',requestPin);
 const resize=new ResizeObserver(queue), observer=new MutationObserver(queue);
 new ResizeObserver(()=>{host.fit?.();queue()}).observe(root);
 window.addEventListener('resize',queue);
 function layerFor(img){
  const parent=img.parentElement;
  if(getComputedStyle(parent).position==='static')parent.style.position='relative';
  const layer=node('div',null,'kr-layer');
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  layer.setAttribute('aria-hidden','true');layer.append(svg);parent.append(layer);
  const obj={img,parent,layer,svg};layers.set(img,obj);
  resize.observe(img);resize.observe(parent);
  observer.observe(img,{attributes:true,attributeFilter:['src','hidden','class']});
  observer.observe(parent,{attributes:true,attributeFilter:['hidden','class']});
  img.addEventListener('load',queue);
  layer.addEventListener('pointerdown',e=>onDown(obj,e));
  layer.addEventListener('pointermove',e=>onMove(obj,e));
  layer.addEventListener('pointerup',e=>onUp(obj,e));
  for(const ev of ['pointercancel','lostpointercapture'])layer.addEventListener(ev,e=>{if(gesture?.id===e.pointerId)dropGesture()});
  for(const ev of ['click','dblclick','touchstart','touchmove','touchend','contextmenu','dragstart'])layer.addEventListener(ev,e=>{
   e.stopPropagation();if(e.cancelable&&['click','dblclick','contextmenu','dragstart'].includes(ev))e.preventDefault()
  },{passive:false});
  return obj
 }
 function refresh(){
  raf=0;const p=current();if(!p)return;
  if(lastIndex!==host.index()){
   lastIndex=host.index();
   if(gesture)dropGesture();
   if(selected&&active()?.viewId!==p.viewId){selected='';writing='';update()}
  }
  const seen=new Set();
  for(const {img,side} of host.slots()){
   if(!img||!own(cfg.sides,side))continue;
   const o=layers.get(img)||layerFor(img),{parent,layer}=o;
   if(!img.isConnected||!img.complete||!img.naturalWidth||!img.clientWidth||!img.clientHeight||!img.getClientRects().length){layer.style.display='none';continue}
   seen.add(img);o.side=side;
   const b=img.getBoundingClientRect(),pr=parent.getBoundingClientRect();
   let W=b.width,H=b.height;
   if(getComputedStyle(img).objectFit==='contain'){
    const k=Math.min(W/p.view[2],H/p.view[3]);W=p.view[2]*k;H=p.view[3]*k
   }
   o.W=W;o.H=H;
   const left=b.left-pr.left-parent.clientLeft+parent.scrollLeft+(b.width-W)/2;
   const top=b.top-pr.top-parent.clientTop+parent.scrollTop+(b.height-H)/2;
   Object.assign(layer.style,{display:show?'block':'none',left:left+'px',top:top+'px',width:W+'px',height:H+'px'});
   layer.classList.toggle('kr-draw',tool!=='browse');
   layer.dataset.side=side;paint(o,p)
  }
  for(const [img,o] of layers)if(!seen.has(img))o.layer.style.display='none'
  pinNote()
 }
 function paint(o,p){
  const preview=gesture?.mark;
  const items=marks.filter(m=>m.viewId===p.viewId&&m.id!==preview?.id);
  if(preview)items.push(preview);
  o.svg.setAttribute('viewBox','0 0 '+o.W+' '+o.H);
  o.svg.innerHTML=show?items.map(m=>shape(m,xy(m.points,p.view,o.W,o.H),!preview&&m.id===selected&&tool!=='browse')).join(''):''
 }
 function point(o,e){
  const r=o.layer.getBoundingClientRect(),[l,t,w,h]=current().view;
  return [l+clip(Math.round((e.clientX-r.left)*w/r.width),0,w-1),t+clip(Math.round((e.clientY-r.top)*h/r.height),0,h-1)]
 }
 function distance(x,y,u,v,a,b){
  const s=clip(((a-x)*(u-x)+(b-y)*(v-y))/((u-x)**2+(v-y)**2||1),0,1);
  return Math.hypot(a-x-s*(u-x),b-y-s*(v-y))
 }
 function hitTest(o,e){
  const r=o.layer.getBoundingClientRect(),a=e.clientX-r.left,b=e.clientY-r.top;
  const candidates=marks.filter(m=>m.viewId===current().viewId).reverse();
  const radius=e.pointerType==='touch'?12:7;
  if(active()&&active().viewId===current().viewId){
   const t=active(),p=xy(t.points,current().view,o.W,o.H);
   const handle=handles(t,p).findIndex(([x,y])=>Math.hypot(a-x,b-y)<=radius+2);
   if(handle>=0)return {mark:t,action:'resize',handle}
  }
  for(const m of candidates){
   const [x,y,u,v]=xy(m.points,current().view,o.W,o.H);
   const d=m.kind==='arrow'?distance(x,y,u,v,a,b):
     Math.min(distance(x,y,u,y,a,b),distance(u,y,u,v,a,b),distance(u,v,x,v,a,b),distance(x,v,x,y,a,b));
   if(d<radius)return {mark:m,action:'move'}
  }
  return null
 }
 function onDown(o,e){
  if(tool==='browse'||!e.isPrimary||e.button!==0||gesture)return;
  e.preventDefault();e.stopPropagation();
  // A press alone must not hide the editor, move it to the other side or preview a box.
  gesture={o,id:e.pointerId,viewId:current().viewId,start:point(o,e),at:[e.clientX,e.clientY],
           hit:e.shiftKey?null:hitTest(o,e)};
  o.layer.setPointerCapture(e.pointerId)
 }
 function beginMark(g){
  if(!g.hit&&marks.length>=cfg.limit){toast('本批标记已满，请先导出。');return false}
  pendingFocus='';$('note').blur();
  const [x,y]=g.start;
  g.mark=g.hit?{...g.hit.mark}:{id:uid(),viewId:g.viewId,kind:tool,side:g.o.side,points:[x,y,x,y],note:''};
  g.origin=g.mark.points.slice();
  return true
 }
 function onMove(o,e){
  if(!gesture||gesture.id!==e.pointerId||o!==gesture.o){
   if(!gesture&&e.pointerType==='mouse'){
    const h=hitTest(o,e);
    o.layer.style.cursor=h?.action==='resize'?'grab':h?'move':'crosshair'
   }
   return
  }
  e.preventDefault();e.stopPropagation();
  const g=gesture;
  if(!g.mark){
   if(Math.hypot(g.at[0]-e.clientX,g.at[1]-e.clientY)<=3)return;
   if(!beginMark(g)){dropGesture();return}
  }
  const [x,y]=g.start,[l,t,w,h]=current().view,[u,v]=point(o,e),[a,b,c,d]=g.origin;
  let coords;
  if(g.hit?.action==='move'){
   const dx=clip(u-x,l-Math.min(a,c),l+w-1-Math.max(a,c)),dy=clip(v-y,t-Math.min(b,d),t+h-1-Math.max(b,d));
   coords=[a+dx,b+dy,c+dx,d+dy]
  }else if(g.hit?.action==='resize'){
   if(g.mark.kind==='arrow')coords=g.hit.handle===0?[u,v,c,d]:[a,b,u,v];
   else{const [fx,fy]=handles(g.mark,g.origin)[(g.hit.handle+2)%4];coords=rect(fx,fy,u,v)}
  }else coords=g.mark.kind==='arrow'?[x,y,u,v]:rect(x,y,u,v);
  g.mark.points=coords;queue()
 }
 function tapArrow(g){
  const [x,y]=g.start,[l,t,w,h]=current().view;
  const a=Math.max(1,Math.round(w*Math.min(.26,46/g.o.W)));
  const b=Math.max(1,Math.round(h*Math.min(.26,38/g.o.H)));
  return [clip(x+(x>=l+w/2?-a:a),l,l+w-1),clip(y+(y>=t+h/2?-b:b),t,t+h-1),x,y]
 }
 function dropGesture(){
  const g=gesture;gesture=null;
  if(g?.o.layer.hasPointerCapture(g.id))g.o.layer.releasePointerCapture(g.id);
  if(g?.mark)queue()
 }
 function onUp(o,e){
  if(!gesture||gesture.id!==e.pointerId||gesture.o!==o)return;
  onMove(o,e);const g=gesture;if(!g)return;
  dropGesture();
  if(g.viewId!==current()?.viewId)return;
  const tap=!g.mark;
  if(tap&&boxTool()){
   if(document.activeElement===$('note')&&active()?.kind==='dashed')$('note').blur();
   return
  }
  if(tap&&!beginMark(g))return;
  pinSide=o.side;
  const m=g.mark;
  if(tap&&!g.hit)m.points=tapArrow(g);
  if(e.pointerType==='mouse'&&(!g.hit||tap))pendingFocus=m.id;
  if(tap&&g.hit){selected=m.id;writing='';update();return}
  if(m.kind!=='arrow'){
   const [l,t,w,h]=current().view,p=m.points;
   if(p[0]===p[2])p[2]<l+w-1?p[2]++:p[0]--;
   if(p[1]===p[3])p[3]<t+h-1?p[3]++:p[1]--
  }
  if(!check(m)){toast('这次没有画出范围，请重新拖动。');return}
  change(g.hit?marks.map(t=>t.id===m.id?m:t):[...marks,m],m.id)
 }
 function jumpTo(m){
  $('panel').close();host.jump(keys.get(m.viewId));show=true;selected=m.id;tool=m.kind;writing='';pinSide=m.side;update();
  requestAnimationFrame(()=>{host.focus?.(m);queue()})
 }
 function included(m,kind){
  return (!scopeHere||pageOf(m).page===current().page)&&(kind==='all'||kind===m.kind||(kind==='blank'&&!m.note.trim()))
 }
 function listCounts(){
  const here=marks.filter(m=>!scopeHere||pageOf(m).page===current().page);
  $('total').textContent=here.filter(m=>!!m.note.trim()).length+' / '+here.length+' 已批注';
  $('local').textContent=local&&!conflict?'自动保存，点页码返回标记位置。':'本机自动保存不可用，请及时导出。';
  for(const el of $('filters').children)el.textContent=el.dataset.label+' '+marks.filter(m=>included(m,el.dataset.type)).length
 }
 function renderList(){
  $('filters').replaceChildren();$('rows').replaceChildren();
  $('scope').setAttribute('aria-pressed',String(scopeHere));
  $('scope').textContent='只看本页 · '+pad(current().page);
  for(const [k,name] of Object.entries({all:'全部',solid:'大错',dashed:'排版',arrow:'待查',blank:'未批注'})){
   const b=node('button',name);b.dataset.type=k;b.dataset.label=name;b.setAttribute('aria-pressed',String(k===filter));
   b.onclick=()=>{filter=k;renderList()};$('filters').append(b)
  }
  listCounts();
  const rows=marks.map((m,i)=>({m,i})).filter(({m})=>included(m,filter))
   .sort((a,b)=>keys.get(a.m.viewId)-keys.get(b.m.viewId)||a.i-b.i);
  for(const {m,i} of rows){
   const row=node('div',null,'kr-item'),b=node('button',null,'kr-row');
   const label=pad(pageOf(m).page)+' 页 · '+labels[m.kind];
   row.dataset.k=m.kind;
   b.append(node('strong',label),node('small',cfg.sides[m.side]+'　#'+(i+1)+'　定位 ↗'));
   b.title='回到第 '+pageOf(m).page+' 页查看这处标记';
   b.onclick=()=>jumpTo(m);
   const input=node('textarea',null,'kr-comment');
   input.rows=2;input.maxLength=cfg.maxNote;input.value=m.note;input.spellcheck=false;
   input.placeholder='写下这处要改什么…';
   input.setAttribute('aria-label',label+' 第 '+(i+1)+' 处批注');
   input.oninput=()=>editNote(m.id,input.value);
   input.onblur=()=>{writing=''};
   input.onfocus=()=>{if(input.scrollHeight>input.clientHeight)input.style.height=Math.min(154,input.scrollHeight+6)+'px'};
   row.append(b,input);$('rows').append(row)
  }
  if(!rows.length)$('rows').append(node('div',marks.length?(filter==='blank'?'当前范围没有待补写的标记。':'当前范围没有这类标记。'):'在任一侧画箭头或框，松手后就能在标记旁写批注。\n每条批注都会随标记一起导出。','kr-empty'));
  $('rows').scrollTop=0
 }
 $('scope').onclick=()=>{scopeHere=!scopeHere;renderList()};
 $('open').onclick=()=>{finish();filter='all';scopeHere=false;renderList();$('panel').showModal()};
 $('close').onclick=$('back').onclick=()=>$('panel').close();$('textclose').onclick=()=>$('textbox').close();

 // Match only intersecting text. These are suggestions, never edit instructions.
 function nearby(m,p){
  const [x,y,u,v]=m.points;
  const a=[];
  for(const c of p.cues||[]){
   const [l,t,w,h]=c.box;
   const inside=u>=l&&u<=l+w&&v>=t&&v<=t+h;
   const overlap=Math.max(0,Math.min(u,l+w)-Math.max(x,l))*Math.max(0,Math.min(v,t+h)-Math.max(y,t));
   if(m.kind==='arrow'?!inside:!overlap)continue;
   a.push({score:m.kind==='arrow'?-w*h:overlap/(w*h||1),num:c.num||'',layerId:c.layerId||'',zh:(c.zh||'').slice(0,140)})
  }
  return a.sort((a,b)=>b.score-a.score).slice(0,5).map(({score,...c})=>c)
 }
 function batch(){
  return {schema:cfg.schema,bookId:cfg.bookId,title:cfg.title,revision:cfg.revision,exportedAt:new Date().toISOString(),
   guide:'阅读页从 1 起算。整张原图像素，左上角为 (0,0)。箭头为尾 x,y 到尖 x,y，以尖端为准。框为左上 x,y 到右下 x,y。文字层仅为邻近候选。',
   kinds:cfg.kinds,marks:marks.map((m,i)=>{
    const p=pageOf(m);
    return {...simple(m),number:i+1,page:p.page,pageId:p.pageId,source:p.source,final:p.final,size:p.size,
     imageId:p.imageId,view:p.view,meaning:cfg.kinds[m.kind],location:cfg.sides[m.side],
     ...(m.kind==='arrow'?{tip:m.points.slice(2)}:{box:[m.points[0],m.points[1],m.points[2]-m.points[0],m.points[3]-m.points[1]]}),
     candidates:nearby(m,p)}
   })}
 }
 function menu(b){$('menu').hidden=!b;$('more').setAttribute('aria-expanded',String(b))}
 $('more').onclick=()=>menu($('menu').hidden);
 document.addEventListener('click',e=>{if(!e.target.closest?.('.kr-split'))menu(false)});
 function filename(ext){
  const d=new Date(),four=v=>String(v).padStart(2,'0');
  const stamp=d.getFullYear()+four(d.getMonth()+1)+four(d.getDate())+'-'+four(d.getHours())+four(d.getMinutes())+four(d.getSeconds());
  return cfg.title.replace(/[\\/:*?"<>|\u0000-\u001f]/g,'_').slice(0,85)+' · 返修标记 · '+stamp+'.'+ext
 }
 function download(blob,ext){
  const url=URL.createObjectURL(blob),link=node('a');
  link.href=url;link.download=filename(ext);link.hidden=true;document.body.append(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),90000)
 }
 function ready(){
  menu(false);if(!marks.length){toast('还没有标记。先选箭头、虚线框或实线框，在页面上拖动。');return false}
  if(gesture||busy)return false;return true
 }
 function jsonSave(data){download(new Blob([JSON.stringify(data,null,2)],{type:'application/json;charset=utf-8'}),'json')}
 $('json').onclick=()=>{if(ready()){jsonSave(batch());toast('已请求下载 JSON。把这个文件发回即可。')}};
 $('copy').onclick=async()=>{
  if(!ready())return;
  const text=JSON.stringify(batch());
  try{await navigator.clipboard.writeText(text);toast('已复制标记，可直接粘贴。')}
  catch{$('text').value=text;$('textbox').showModal();$('text').select()}
 };
 $('import').onclick=()=>{$('file').value='';$('file').click()};
 async function readFile(file){
  if(!file)return;
  const text=await file.slice(0,16*1024*1024+1).text();
  const match=text.match(/<script type="application\/json" id="kr-feedback">([\s\S]*?)<\/script>/);
  let data;
  try{data=JSON.parse(match?match[1]:text)}catch{throw Error('没有可读取的标记，请选用本页导出的 HTML 或 JSON。')}
  if(!data||['schema','bookId','title','revision'].some(k=>data[k]!==cfg[k]))
   throw Error('书名或稿次不符，没有更改现有标记。请用当时的对照页。');
  const input=validated(data.marks,true),byId=new Map(marks.map(m=>[m.id,m])),add=[];
  let dup=0,conflicts=0;
  const key=m=>JSON.stringify([m.viewId,m.side,m.kind,m.points,m.note]);
  const shapes=new Set(marks.map(key));
  for(const m of input){
   if(byId.has(m.id)){
    if(shapes.has(key(m))){dup++;continue}
    m.id=uid();conflicts++
   }
   add.push(m);shapes.add(key(m))
  }
  if(add.length+marks.length>cfg.limit)throw Error('合并后标记太多，请分批处理。');
  if(add.length){
   change([...marks,...add]);jumpTo(add[0]);
   toast('已导入 '+add.length+' 处'+(dup?'，跳过 '+dup+' 条重复项':'')+(conflicts?'，不同版本的备注均已保留':'')+'。可撤销。',4500)
  }else toast(dup?'已导入过这些标记，没有重复添加。':'文件中没有标记。')
 }
 $('file').onchange=async e=>{try{await readFile(e.target.files?.[0])}catch(err){toast(err.message,6500)}};
 function imagesFor(i){
  if(host.pair)return Promise.resolve(host.pair(i));
  const asset=pages[i].asset;
  return new Promise((ok,fail)=>{
   const s=node('script');
   const done=out=>{clearTimeout(timer);s.remove();s.krPair=null;
    if(Array.isArray(out)&&out.length===2&&out.every(t=>/^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(t)))ok(out);
    else fail(Error('读取本地图源失败'))
   };
   const timer=setTimeout(()=>done(null),12000);
   s.onload=()=>done(s.krPair);s.onerror=()=>done(null);
   s.src=asset;document.head.append(s)
  })
 }
 async function imagePair(i){
  const sources=await imagesFor(i);
  return Promise.all(sources.map(async s=>{
   const img=new Image();img.src=s;await img.decode();
   if(img.naturalWidth!==pages[i].view[2]||img.naturalHeight!==pages[i].view[3])throw Error('图源大小不符');
   return img
  }))
 }
 function around(m){
  const [x,y,u,v]=m.points,[l,t,w,h]=m.view;
  let [a,b,c,d]=rect(x,y,u,v);
  if(m.kind==='arrow')for(const cue of pageOf(m).cues||[]){
   const [X,Y,W,H]=cue.box;
   if(u>=X&&u<=X+W&&v>=Y&&v<=Y+H&&W<w*.65&&H<h*.65){
    a=Math.min(a,X);b=Math.min(b,Y);c=Math.max(c,X+W);d=Math.max(d,Y+H)
   }
  }
  const wide=c-a,tall=d-b;
  let W=Math.min(w,Math.max(360,Math.ceil(wide*1.36)+115)),H=Math.min(h,Math.max(320,Math.ceil(tall*1.36)+124));
  W=Math.min(w,Math.max(W,Math.ceil(H*.78)));H=Math.min(h,Math.max(H,Math.ceil(W*.5)));
  return [clip(Math.round((a+c-W)/2),l,l+w-W),clip(Math.round((b+d-H)/2),t,t+h-H),W,H]
 }
 function illustration(img,view,area,items,name,overview){
  const [x,y,w,h]=area,r=Math.min(1,(overview?580:980)/Math.max(w,h*.72));
  const canvas=document.createElement('canvas');canvas.width=Math.max(1,Math.round(w*r));canvas.height=Math.max(1,Math.round(h*r));
  const ctx=canvas.getContext('2d',{alpha:false});ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.imageSmoothingQuality='high';ctx.drawImage(img,x-view[0],y-view[1],w,h,0,0,canvas.width,canvas.height);
  const pic=canvas.toDataURL('image/jpeg',overview ? .86 : .94);canvas.width=canvas.height=1;
  if(pic==='data:,')throw Error('无法生成图像');
  const W=520,H=h*W/w;
  let svg='';
  for(const m of items){
   const points=xy(m.points,area,W,H);svg+=shape(m,points);
   if(overview){
    const X=clip(points[0]-8,13,W-14),Y=clip(points[1]-9,13,Math.max(13,H-14));
    svg+='<circle cx="'+X+'" cy="'+Y+'" r="11" fill="'+ink[m.kind]+'" stroke="white" stroke-width="1.5"/><text x="'+X+'" y="'+(Y+4)+'" text-anchor="middle" fill="white" font-size="'+(m.number<100?12:9)+'" font-weight="bold">'+m.number+'</text>'
   }
  }
  return '<figure><figcaption>'+fmt(name)+'</figcaption><div><img alt="'+fmt(name)+'" src="'+pic+'"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '+W+' '+H+'" preserveAspectRatio="none">'+svg+'</svg></div></figure>'
 }

 function intro(data,groups){
  const island=JSON.stringify(data).replaceAll('<','\\u003c').replaceAll('>','\\u003e').replaceAll('&','\\u0026');
  const comments=data.marks.filter(m=>m.note.trim()).sort((a,b)=>a.page-b.page||a.number-b.number);
  const index=comments.length?'<details id="comments" open><summary>批注索引 · '+comments.length+' 条</summary>'+
    comments.map(m=>'<p style="line-height:1.55"><a href="#mark'+m.number+'">'+pad(m.page)+' 页　#'+m.number+'　'+fmt(labels[m.kind])+'</a>'+fmt(m.note)+'</p>').join('')+'</details>':'';
  return '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'+
   '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'+
   '<title>'+fmt(cfg.title)+' · 返修标记</title><script type="application/json" id="kr-feedback">'+island+'<\/script>'+
   '<style>*{box-sizing:border-box}body{background:#f1f0ec;color:#24232a;font:15px/1.65 "Microsoft YaHei UI",sans-serif;max-width:1170px;padding:18px;margin:auto}header,article{background:#fff;border:1px solid #d9d7d2;border-radius:12px;padding:18px 24px;margin:0 0 13px}header{border-top:4px solid #277261}h1,h2,h3,p,figure{margin:0}h1{font-size:23px}h2{font-size:19px;margin:28px 0 9px}h3{font-size:16px}small,figcaption{color:#615f68;font-size:13px}a{display:inline-block;color:#18604e;margin:2px 12px 0 0;text-underline-offset:3px}.cols{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:10px}figure{min-width:0}figure div{position:relative;border:1px solid #dfded9}img{display:block;width:100%;height:auto}svg{position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none}p{margin-top:8px;white-space:pre-wrap;overflow-wrap:anywhere}#hide:checked~main svg{display:none}article{break-inside:avoid}label{cursor:pointer}details{margin-bottom:14px}summary{cursor:pointer}span{display:inline-block;margin-right:18px}nav{margin-top:7px}footer{padding:12px 0 22px}#hide{accent-color:#166757}@media(max-width:630px){body{padding:10px}header,article{padding:10px}.cols{gap:6px}h1{font-size:20px}small{font-size:12px}}@media print{body{background:white;padding:0}nav,#hide,label{display:none}}</style></head><body id="start">'+
   '<header><small>柴猫猫个人汉化　 /　 返修标记</small><h1>'+fmt(data.title)+'</h1><p>'+groups.size+' 页　 /　 '+data.marks.length+' 处</p>'+
   Object.keys(labels).map(k=>'<span style="color:'+ink[k]+'">'+fmt(cfg.kinds[k])+'　'+data.marks.filter(m=>m.kind===k).length+'</span>').join('')+
   '<nav>'+[...groups.keys()].map(i=>'<a href="#page'+i+'">'+pad(pages[i].page)+'</a>').join('')+'</nav></header>'+
   index+'<input id="hide" type="checkbox"><label for="hide">暂时隐藏标记，看底图</label><main>'
 }
 async function makeHtml(data){
  const groups=new Map();
  for(const m of [...data.marks].sort((a,b)=>keys.get(a.viewId)-keys.get(b.viewId))){
   const i=keys.get(m.viewId);if(!groups.has(i))groups.set(i,[]);groups.get(i).push(m)
  }
  let j=0;
  const chunks=[intro(data,groups)];
  for(const [i,items] of groups){
   const p=pages[i];
   $('status').textContent='生成中 '+(++j)+' / '+groups.size;
   const pair=await imagePair(i);
   const cols=(area,list,overview)=>'<div class="cols">'+pair.map((im,n)=>illustration(im,p.view,area,list,n?'简体中文':'日文原稿',overview)).join('')+'</div>';
   chunks.push('<section id="page'+i+'"><h2>'+pad(p.page)+' 页　<small>'+fmt(p.source)+'　/　'+fmt(p.final)+'　·　'+items.length+' 处</small></h2>');
   chunks.push('<details open><summary>'+((p.view[2]===p.size[0]&&p.view[3]===p.size[1])?'整页对照':'校样对照')+'</summary>'+cols(p.view,items,true)+'</details>');
   for(const m of items){
    const [x,y,u,v]=m.points;
    const loc=m.kind==='arrow'?'箭尖 ('+u+', '+v+')':'左上 ('+x+', '+y+')　右下 ('+u+', '+v+')';
    let stage='';
    if(host.stage&&!['source','final'].includes(m.side)){
     const src=host.stage(i,m.side);
     if(src){
      const im=new Image();im.src=src;await im.decode();
      stage='<div class="cols">'+illustration(im,p.view,around(m),[m],m.location+' · 标记所在图层',false)+'</div>'
     }
    }
    chunks.push('<article id="mark'+m.number+'"><h3 style="color:'+ink[m.kind]+'">#'+m.number+'　'+fmt(cfg.kinds[m.kind])+'</h3><small>'+pad(m.page)+' 页　·　'+fmt(m.location)+'侧标记　·　'+loc+' px</small>'+
     '<p>'+(m.note.trim()?'<strong>批注　</strong>'+fmt(m.note):'<small>未写批注</small>')+'</p>'+cols(around(m),[m],false)+stage+'</article>')
   }
   chunks.push('<a href="#start">回到页码 ↑</a></section>');
   await new Promise(resolve=>setTimeout(resolve,0))
  }
  chunks.push('</main><footer><small>稿次 '+fmt(cfg.revision)+'　·　'+fmt(data.exportedAt)+'　·　文件已包含返修坐标，可在对应版本的对照页中导入。</small></footer></body></html>');
  return new Blob(chunks,{type:'text/html;charset=utf-8'})
 }
 $('export').onclick=async()=>{
  if(!ready())return;
  const data=batch();busy=true;update();
  try{
   const result=await makeHtml(data);
   download(result,'html');toast('已请求下载 '+data.marks.length+' 处标记的图文 HTML。只需回传这一个文件。',5000)
  }catch{
   jsonSave(data);toast('图文导出失败，已改为导出含完整坐标的 JSON。请保留工程中的标记图源。',6500)
  }finally{busy=false;update()}
 };
 document.addEventListener('keydown',e=>{
  if(e.isComposing||e.keyCode===229){if(root.contains(e.target))e.stopImmediatePropagation();return}
  if($('panel').open||$('textbox').open){e.stopImmediatePropagation();return}
  if(document.querySelector('dialog[open]'))return;
  if(e.target instanceof Element&&e.target.matches('input:not([type=range]),select,textarea,[contenteditable=true]')){
   if(root.contains(e.target)){
    if(e.target===$('note')){
     if((e.key==='Enter'&&!e.shiftKey)||e.key==='Escape'){e.preventDefault();finish()}
     else if((e.ctrlKey||e.metaKey)&&!e.target.value&&!writing&&e.key.toLowerCase()==='z'){
      e.preventDefault();$(e.shiftKey?'redo':'undo').click()
     }
    }
    e.stopImmediatePropagation()
   }
   return
  }
  const k=e.key.toLowerCase(),mod=e.metaKey||e.ctrlKey;
  let handled=true;
  if(e.altKey)return;
  if(mod&&k==='z')$(e.shiftKey?'redo':'undo').click();
  else if(mod&&k==='y')$('redo').click();
  else if(mod)return;
  else if(k==='escape'){
   if(!$('menu').hidden)menu(false);
   else if(gesture)dropGesture();
   else if(tool!=='browse')choose('browse');else handled=false
  }else if(k==='delete'&&active())remove();
  else if(k==='enter'&&active()&&e.target.tagName!=='BUTTON')finish();
  else if(k==='h')$('eye').click();
  else if(!e.repeat&&['a','d','s'].includes(k))choose(({a:'arrow',d:'dashed',s:'solid'})[k]);
  else handled=false;
  if(handled){e.preventDefault();e.stopImmediatePropagation()}
 },true);
 update();refresh();
 return Object.freeze({refresh:queue,get drawing(){return tool!=='browse'},get dragging(){return !!gesture?.mark},get count(){return marks.length}})
}
