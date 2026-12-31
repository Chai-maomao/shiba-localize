/* Cursor-centred image zoom for the full reader and the crop comparison sheet.
   All dimensions stay in layout pixels, so overlays retain original coordinates. */
'use strict';
function linkedWheelZoom({root,visible,dimensions,apply,reset,manual,spine=false}){
 const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
 const distance=(x,l,r)=>Math.max(l-x,x-r,0);
 const registered=new Set();
 let factor=0,frame=0,anchor=null,baseWidth=0,split=null;
 function unsplit(){
  if(split)split.style.removeProperty('grid-template-columns');
  split=null
 }
 function normal(){
  unsplit();
  factor=0;anchor=null;baseWidth=0;
  if(frame)cancelAnimationFrame(frame);frame=0;
  for(const p of registered){p.removeAttribute('data-wheel');p.style.removeProperty('padding')}
 }
 function imageRect(el){
  const r=el.getBoundingClientRect();
  if(getComputedStyle(el).objectFit!=='contain')return r;
  const [w,h]=dimensions(),s=Math.min(r.width/w,r.height/h);
  return {left:r.left+(r.width-w*s)/2,top:r.top+(r.height-h*s)/2,width:w*s,height:h*s}
 }
 function track(pane){
  if(registered.has(pane))return;
  registered.add(pane);
  pane.addEventListener('scroll',()=>{
   if(!manual()||!pane.clientWidth)return;
   for(const {pane:p} of visible()){
    if(p===pane||!p.clientWidth)continue;
    if(Math.abs(p.scrollLeft-pane.scrollLeft)>1)p.scrollLeft=pane.scrollLeft;
    if(Math.abs(p.scrollTop-pane.scrollTop)>1)p.scrollTop=pane.scrollTop
   }
  },{passive:true})
 }
 function under(e){
  const a=visible().filter(o=>o.el.getClientRects().length);
  const score=({pane,el})=>{
   if(pane.contains(e.target))return -1;
   const r=el.getBoundingClientRect();
   return distance(e.clientX,r.left,r.right)+distance(e.clientY,r.top,r.bottom)
  };
  return a.sort((a,b)=>score(a)-score(b))[0]
 }
 function place(){
  frame=0;if(!anchor)return;
  const t=anchor;anchor=null;
  const [w,h]=dimensions();
  unsplit();apply(factor);
  const active=visible(),ref=active.find(a=>a.el===t.el);
  if(!ref)return;
  for(const {pane,el} of active){
   track(pane);pane.dataset.wheel='true';pane.style.padding='0';
   el.style.width=w*factor+'px';el.style.height=h*factor+'px'
  }
  const pane=ref.pane;
  const r=ref.el.getBoundingClientRect();
  // Divide spare width between the outside margins, keeping both complete
  // pages visible until they are actually too wide to fit together.
  let paired=false;
  if(spine&&active.length===2){
   const [left,right]=active.map(a=>a.pane);
   const A=left.getBoundingClientRect(),B=right.getBoundingClientRect();
   const spare=A.width+B.width;
   const extent=r.width+Math.max(left.offsetWidth-left.clientWidth,right.offsetWidth-right.clientWidth);
   const need=Math.ceil(extent);
   const origin=t.clientX-t.x*r.width;
   const aimed=pane===left?origin-A.left+extent:origin-A.left-(B.left-A.right);
   const first=clamp(aimed,need,spare-need);
   if(spare>=need*2&&Math.abs(aimed-first)<=1){
    split=left.parentElement;paired=true;
    split.style.gridTemplateColumns='minmax(0,'+first+'fr) minmax(0,'+(spare-first)+'fr)'
   }
  }
  const pr=pane.getBoundingClientRect();
  const px=t.clientX-pr.left-pane.clientLeft,py=t.clientY-pr.top-pane.clientTop;
  const dx=px-t.x*r.width,dy=py-t.y*r.height;
  // Permit an off-centre crop even when the page and its margin together
  // only just overflow. Otherwise the first step jumps toward the spine.
  function offset(start,room,size){
   const margin=Math.min(room*.38,size*.35);
   return clamp(start,Math.min(room-size,0)-margin,Math.max(0,room-size)+margin)
  }
  const X=offset(dx,pane.clientWidth,r.width),Y=offset(dy,pane.clientHeight,r.height);
  for(const {pane:p,el} of active){
   let x=X;
   if(paired)x=p===active[0].pane?Math.max(0,Math.min(p.clientWidth-r.width,p===pane?X:Infinity)):0;
   else if(spine&&active.length===2&&el!==t.el&&X>=0&&X+r.width<=p.clientWidth)x=p.clientWidth-r.width-X;
   const L=Math.max(0,x),T=Math.max(0,Y);
   const R=Math.max(0,p.clientWidth-r.width-x),B=Math.max(0,p.clientHeight-r.height-Y);
   p.style.padding=[T,R,B,L].map(q=>q+'px').join(' ');
   p.scrollLeft=Math.max(0,-x);p.scrollTop=Math.max(0,-Y)
  }
  window.koharuReview?.refresh()
 }
 root.addEventListener('wheel',e=>{
  if(!e.ctrlKey||e.altKey||e.metaKey||!e.deltaY||document.querySelector('dialog[open]'))return;
  const hit=under(e);if(!hit)return;
  e.preventDefault();
  if(window.koharuReview?.dragging)return;
  const r=imageRect(hit.el);if(!r.width||!r.height)return;
  const [w,h]=dimensions(),step=e.deltaMode===1?32:e.deltaMode===2?125:1;
  const old=frame?factor:r.width/w;
  if(!manual()&&!frame)baseWidth=old;
  const min=Math.max(16/Math.min(w,h),Math.min(.08,(baseWidth||old)*.5));
  const max=Math.max(min,Math.min(24000/Math.max(w,h),Math.max(6,(baseWidth||old)*4)));
  factor=clamp(old*Math.exp(-clamp(e.deltaY*step,-280,280)*.00165),min,max);
  anchor={el:hit.el,x:clamp((e.clientX-r.left)/r.width,0,1),y:clamp((e.clientY-r.top)/r.height,0,1),
          clientX:clamp(e.clientX,r.left,r.left+r.width),clientY:clamp(e.clientY,r.top,r.top+r.height)};
  if(!frame)frame=requestAnimationFrame(place)
 },{passive:false});
 document.addEventListener('keydown',e=>{
  if(!e.ctrlKey||e.altKey||e.metaKey||e.isComposing||document.querySelector('dialog[open]'))return;
  if(e.key!=='0'&&e.code!=='Numpad0')return;
  if(!manual()&&e.target.closest?.('input:not([type=range]),textarea,select,[contenteditable=true]'))return;
  e.preventDefault();normal();reset()
 },true);
 return {normal}
}
