'use strict';
const $=id=>document.getElementById(id), book=JSON.parse($('book').textContent);
const opts=JSON.parse($('reader-options').textContent);
const vp=$('viewport'), spread=$('spread'), figs=[$('jfig'),$('zfig')], views=[...document.querySelectorAll('button[data-mode]')];
let n=0,mode='both',zoom='fit',start=null,selected=null;
const id3=i=>String(i+1).padStart(opts.places,'0'),cap=i=>Math.min(book.length-1,Math.max(0,i));
const fromHash=()=>cap((Number((location.hash.match(/\d+/)||[])[0])||1)-1);
function tag(name,t,cls){const e=document.createElement(name);e.textContent=t;if(cls)e.className=cls;return e}
let manualScale=1;
const wheelZoom=linkedWheelZoom({
 root:vp,spine:true,dimensions:()=>book[n].size,
 visible:()=>figs.filter(f=>!f.hidden).map(el=>({pane:el.parentElement,el})),
 manual:()=>zoom==='manual',
 apply:s=>{
  manualScale=s;zoom='manual';spread.dataset.zoom=zoom;vp.scrollLeft=0;vp.scrollTop=0;
  $('scaleLabel').textContent=Math.round(s*100)+'%';
  $('scale').title='点击回到整页（Ctrl + 0）。按住 Ctrl 滚动鼠标可继续缩放'
 },
 reset:()=>setZoom('fit')
});
function size(){
 if(zoom==='manual'){
  const [w,h]=book[n].size;
  for(const f of figs){f.style.width=w*manualScale+'px';f.style.height=h*manualScale+'px'}
  return
 }
 const s=getComputedStyle(spread),both=mode==='both',w=vp.clientWidth-parseFloat(s.paddingLeft)*2-(both?parseFloat(s.columnGap):0);
 const h=vp.clientHeight-parseFloat(s.paddingTop)*2-(both?22:0);
 const [x,y]=book[n].size;
 let W=zoom==='actual'?x:Math.min(w/(both?2:1),zoom==='fit'?h*x/y:Infinity);
 W=Math.max(44,Math.floor(W));
 for(const f of figs){f.style.width=W+'px';f.style.height=Math.round(W*y/x)+'px'}
}
function setZoom(k,at){
 wheelZoom.normal();
 $('scale').title='Ctrl + 滚轮缩放，Ctrl + 0 还原整页。按 Z 切换整页、适宽、原大';
 const old=zoom;zoom=k;spread.dataset.zoom=k;$('scaleLabel').textContent={fit:'整页',width:'适宽',actual:'原大'}[k];
 size();
 if(at&&zoom==='actual'){
  const f=at.f.getBoundingClientRect(),r=vp.getBoundingClientRect();
  vp.scrollLeft+=f.left+at.x*f.width-r.left-vp.clientWidth/2;
  vp.scrollTop+=f.top+at.y*f.height-r.top-vp.clientHeight/2;
 }else if(old!==zoom){vp.scrollTop=0;vp.scrollLeft=0}
 window.koharuReview?.refresh()
}
function view(k,keep=false){
 if(zoom==='manual'&&k!==mode)setZoom('fit');
 mode=k;spread.dataset.mode=k;
 for(const b of views)b.setAttribute('aria-pressed',String(b.dataset.mode===k));
 $('jfig').hidden=k==='zh';$('zfig').hidden=k==='jp';$('zfig').querySelector('figcaption').textContent=book[n].keep?'简中版 · 保留原图':'简体中文';
 for(const f of figs){f.parentElement.hidden=f.hidden;f.parentElement.dataset.label=f.querySelector('figcaption').textContent}
 if(!keep){$('region').hidden=true;selected=null}
 size();vp.scrollTop=0;vp.scrollLeft=0;window.koharuReview?.refresh();
}
function drawer(open){
 $('drawer').hidden=!open;$('open').setAttribute('aria-pressed',String(open));
 if(open)notes();size()
}
function locate(i,t){
 if(i!==n){$('find').value='';page(i)}
 if(innerWidth<=720)drawer(false);
 view('both',true);setZoom('fit');
 const [w,h]=book[n].size, [x,y,a,b]=t.box;
 const frame=$('region');selected=t;
 const left=Math.max(0,x-5),top=Math.max(0,y-5);
 Object.assign(frame.style,{left:(left*100/w)+'%',top:(top*100/h)+'%',width:(Math.min(a+10,w-left)*100/w)+'%',height:(Math.min(b+10,h-top)*100/h)+'%'});
 frame.hidden=false;
}
function row(i,t,showPage){
 const b=tag('button','','entry');b.append(tag('small',(showPage?id3(i)+' · ':'')+t.s+'　'+t.font),tag('b',t.zh.replaceAll('\n','　')),tag('span',t.ja));
 b.title=t.num+'　'+t.loc;b.onclick=()=>t.box?locate(i,t):page(i);return b;
}
function squash(s){return s.replace(/\s+/g,'').toLowerCase()}
function notes(){
 const out=$('notes'),q=squash($('find').value),pg=book[n];
 out.replaceChildren();out.scrollTop=0;
 if(!q&&!pg.text.length&&!pg.reading.length&&!pg.description)out.append(tag('div','本页可直接在画面上标记。','sub'));
 $('chapter').textContent=q?'搜索全书':id3(n)+'　'+pg.title;
 if(q){
  const entries=document.createDocumentFragment();let count=0;
  for(const [i,p] of book.entries()){
   const matches=p.text.filter(t=>[t.zh,t.ja,t.s,t.num].some(a=>squash(a).includes(q)));
   if(matches.length)for(const t of matches){entries.append(row(i,t,true));count++}
   else for(const [a,b] of p.reading)if(squash(a+b).includes(q)){
    const e=tag('button',id3(i)+' · '+a+'　'+b,'entry');
    e.onclick=()=>{$('find').value='';page(i);if(innerWidth<=720)drawer(false)};
    entries.append(e);count++
   }
  }
  out.append(tag('div',count?'共 '+count+' 处，点选可跳转到对应书页。':'没有找到匹配项。试试更短的词。','sub'),entries);return
 }
 out.append(tag('div',pg.description||('原稿 '+pg.filename+'　·　'+pg.text.length+' 条对照'),'sub'));
 if(pg.text.length){
  const d=tag('details','');d.append(tag('summary','逐层对照与定位'),tag('div','点一条可在原稿上标出位置。日文含识别结果和手写辨读，以原图为准。','sub'));
  for(const t of pg.text)d.append(row(n,t,false));
  out.append(d);
 }
 for(const [name,line] of pg.reading){
  const p=tag('p',''),l=tag('em',name);l.dataset.actor=String(opts.actors.indexOf(name[0])+1);p.dataset.sound=String(['气音','拟声'].includes(name));
  p.append(l,document.createTextNode(line));out.append(p);
 }
}
function page(i){
 if(zoom==='manual'&&cap(Math.trunc(i))!==n)setZoom('fit');
 n=cap(Math.trunc(i));const id=id3(n);
 $('where').textContent=book[n].title;$('jump').value=id;$('slide').value=n+1;
 $('slide').style.setProperty('--val',100*n/Math.max(1,book.length-1)+'%');
 $('prev').disabled=n===0;$('next').disabled=n===book.length-1;
 $('problem').hidden=true;$('region').hidden=true;selected=null;
 $('jp').src=book[n].source;$('zh').src=book[n].final;
 document.title=opts.title+' · '+id+' / '+id3(book.length-1);
 view(mode);if(!$('drawer').hidden)notes();
 if(location.hash!=='#'+id){try{history.replaceState(null,'','#'+id)}catch{location.hash=id}}
}
for(const id of ['jp','zh'])$(id).onerror=()=>{$('problem').hidden=false};
for(const b of views)b.onclick=()=>view(b.dataset.mode);
$('prev').onclick=()=>page(n-1);$('next').onclick=()=>page(n+1);
$('jump').onfocus=e=>e.target.select();
$('jump').onchange=e=>page((Number(e.target.value)||n+1)-1);
$('jump').onkeydown=e=>{if(e.key==='Enter')e.target.blur()};
$('find').oninput=notes;$('slide').oninput=e=>page(Number(e.target.value)-1);
$('scale').onclick=()=>setZoom(({fit:'width',width:'actual',actual:'fit',manual:'fit'})[zoom]);
$('help').onclick=()=>$('keys').showModal();$('dismiss').onclick=()=>$('keys').close();
$('open').onclick=()=>drawer($('drawer').hidden);$('close').onclick=()=>drawer(false);
for(const f of figs)f.onclick=e=>{
 if(window.koharuReview?.drawing)return;
 let r=f.getBoundingClientRect();
 setZoom(zoom==='actual'||zoom==='manual'?'fit':'actual',{f,x:(e.clientX-r.left)/r.width,y:(e.clientY-r.top)/r.height});
};
vp.addEventListener('touchstart',e=>{start=!window.koharuReview?.drawing&&e.touches.length===1?e.touches[0]:null},{passive:true});
vp.addEventListener('touchend',e=>{
 if(window.koharuReview?.drawing||!start||zoom!=='fit')return;
 const stop=e.changedTouches[0],dx=stop.clientX-start.clientX,dy=stop.clientY-start.clientY;start=null;
 if(Math.abs(dx)>55&&Math.abs(dx)>Math.abs(dy)*2)page(n+(dx<0?1:-1));
},{passive:true});
document.addEventListener('keydown',e=>{
 if(e.isComposing||e.metaKey||e.altKey||e.ctrlKey||$('keys').open)return;
 if(e.key==='Escape'){
  if($('find').value){$('find').value='';notes()}else if(!$('drawer').hidden)drawer(false);
  else if(zoom!=='fit')setZoom('fit');else $('region').hidden=true;
  e.target.blur();return
 }
 if(e.target.tagName==='INPUT'&&e.target.type!=='range')return;
 const k=e.key.toLowerCase();
 if(k==='arrowright'||k==='pagedown')page(n+1);
 else if(k==='arrowleft'||k==='pageup')page(n-1);
 else if(k==='home')page(0);else if(k==='end')page(book.length-1);
 else if(['1','2','3'].includes(k))view(['zh','jp','both'][Number(k)-1]);
 else if(k==='z')$('scale').click();else if(k==='t')$('open').click();
 else if(k==='/'){drawer(true);$('find').focus()}else if(k==='?')$('help').click();else return;
 e.preventDefault();
});
addEventListener('hashchange',()=>{if(n!==fromHash())page(fromHash())});
new ResizeObserver(()=>size()).observe(vp);page(fromHash());
