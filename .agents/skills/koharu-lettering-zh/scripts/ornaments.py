"""Small outlined decorative marks near lettering. Read pixels only, never edit a mask.
A candidate is an invitation to compare the original, not a decision about its text.
"""
from functools import lru_cache
import numpy as np

def components(pixels):
    # 8-connected scanline runs in a bounded neighbourhood. Optional CV packages are unnecessary.
    h,w=pixels.shape
    cells=np.pad(pixels,((0,0),(1,1)),constant_values=False)
    ys,xs=np.nonzero(cells[:,1:]!=cells[:,:-1])
    if len(ys)>7200:return
    prev=[];last=-2;row=[]
    starts=[];roots=[]
    def find(i):
        while i!=roots[i]:
            roots[i]=roots[roots[i]]
            i=roots[i]
        return i
    for y,l,r in zip(ys[::2].tolist(),xs[::2].tolist(),xs[1::2].tolist()):
        if y!=last:
            prev=row if y==last+1 else []
            row=[];last=y;cursor=0
        node=len(roots);roots.append(node);starts.append((y,l,r))
        while cursor<len(prev) and prev[cursor][1]<l:cursor+=1
        j=cursor
        while j<len(prev):
            x,_,parent=prev[j]
            if x>r:break
            roots[find(parent)]=node
            j+=1
        row.append((l,r,node))
    groups={}
    for i,entry in enumerate(starts):groups.setdefault(find(i),[]).append(entry)
    for rows in groups.values():
        t=rows[0][0];b=rows[-1][0]+1
        if b-t<6 or b-t>85 or t==0 or b==h:continue
        l=min(r[1] for r in rows);r=max(r[2] for r in rows)
        if not 7<=r-l<=96 or l==0 or r==w or not .8<=(r-l)/(b-t)<=2.15:continue
        count=sum(stop-start for _,start,stop in rows)
        if count<19 or not .14<=count/((r-l)*(b-t))<=.72:continue
        m=np.zeros((b-t,r-l),bool)
        for y,x,stop in rows:m[y-t,x-l:stop-l]=True
        yield (l,t,r,b),m

@lru_cache(maxsize=1)
def models():
    # A pointed lower end, a small inward notch and two lobes. Try slanted pen strokes too.
    path=np.array([[.5,.34],[.38,.13],[.21,.08],[.07,.17],[.08,.37],[.24,.63],[.5,.93],
                   [.76,.63],[.92,.37],[.93,.17],[.79,.08],[.62,.13],[.5,.34]],dtype=np.float32)
    samples=np.vstack([path[:-1]*s+path[1:]*(1-s) for s in (0,.5)])
    rows=[]
    for slant in (-.34,0,.34):
        for tilt in (-.45,0,.45):
            m=samples@np.array([[1,tilt],[slant,1]],dtype=np.float32)
            m=(m-m.min(0))/(m.max(0)-m.min(0))
            rows.append(m*.89+.055)
    return np.array(rows)

def counters(m):
    # Four-connected background against eight-connected ink. Suppress isolated pinholes.
    plane=np.pad(~m,1,constant_values=True)
    plane[0,0]=False
    pending=[(0,0)]
    h,w=plane.shape
    while pending:
        y,x=pending.pop()
        for yy,xx in ((y,x+1),(y,x-1),(y+1,x),(y-1,x)):
            if 0<=yy<h and 0<=xx<w and plane[yy,xx]:
                plane[yy,xx]=False;pending.append((yy,xx))
    return plane[1:-1,1:-1]

def outlined(m):
    # Use a hollow interior as a prerequisite, then evaluate both the contour and the fill.
    h,w=m.shape
    y,x=np.nonzero(m)
    if len(x)>1300:return False
    px=np.stack(((x+.5)/w,(y+.5)/h),axis=1).astype(np.float32)
    central=(np.abs(px[:,0]-.50)<.15)&(np.abs(px[:,1]-.50)<.13)
    if int(central.sum())>max(3,.089*h*w*.83):return False
    counter=counters(m)
    if int(counter.sum())<max(4,.035*w*h):return False
    # Round kana counters and voicing marks are frequent neighbours. Look for a notch
    # relative to the two shoulders and a tapered tip, allowing for a slanted baseline.
    axis=(np.arange(w)+.5)/w
    mid=(axis>.29)&(axis<.71)
    left=axis<.34;right=axis>.66
    top=m.argmax(0)/h;bottom=m[::-1].argmax(0)/h
    a,b=top[left].min(),top[right].min()
    notch=(top[mid]-a-(axis[mid]-.2)/.6*(b-a)).max()
    tip=(bottom[left].mean()+bottom[right].mean())*.5-bottom[mid].min()
    if not .055<notch<.43 or tip<.19:return False
    # A long vertical through the opening (ゅ) or a level mid-bar (4) belongs to the letter.
    if m[:,mid].mean(0).max()>.86 or m[int(.4*h):int(.72*h)].mean(1).max()>.9:return False
    y0,x0=np.nonzero(counter)
    if not (.32<=(y0.mean()+.5)/h<=.665 and .30<=(x0.mean()+.5)/w<=.70):return False
    if w<1.12*h and not .40<=(x0.mean()+.5)/w<=.60:return False
    shapes=models()
    dx=shapes[:,:,None,0]-px[None,None,:,0]
    dy=shapes[:,:,None,1]-px[None,None,:,1]
    dist=dx*dx+dy*dy
    outside=dist.min(2)
    across=dist.min(1)
    ok=((outside<.155**2).sum(1)>=22)&(outside.mean(1)<.0105)&((across<.186**2).mean(1)>.85)
    return bool(ok.any())

def touched(pixels,selected):
    for box,m in components(pixels):
        l,t,r,b=box
        n=int((m&selected[t:b,l:r]).sum())
        if n>=4 and outlined(m):yield box,n
