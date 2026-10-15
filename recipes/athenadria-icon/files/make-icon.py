#!/usr/bin/env python3
"""Regenerate the Athenadria mark from the source photograph.

    python3 -I make-icon.py [--outdir DIR]

Pipeline, in order:
  1. GrabCut, seeded from the traced hairline, separates subject from wall.
  2. A two-cluster background model (beige wall + dark furniture, each gated
     by local texture) erases what GrabCut left behind in the corners.
  3. The outline is resampled to 1400 points and low-passed with a circular
     moving average.  WIN is the one number worth retuning: 11 keeps the nose
     and lips, 17 starts to lose them, 25 rounds the face away entirely.
  4. The silhouette is intersected with a circle placed on the FACE, not on
     the head, so open background falls inside the medallion and the profile
     reads against it.  The photo is framed too tightly for a free-standing
     head silhouette - the hair leaves the frame on two sides - which is why
     the mark is a medallion and not a cut-out head.
  5. Emits PNG sizes, an SVG, the half-block terminal art, and the cutout.
"""
import cv2, numpy as np, os, argparse
from PIL import Image, ImageDraw, ImageFont

WIN       = 11                      # outline smoothing; see note 3 above
CIRCLE    = (430, 830, 760)         # cx, cy, r in source pixels (pre-pad)
PAD       = 900                     # left padding so the circle has room
HAIRLINE  = [(200,176),(350,80),(500,45),(659,34),(800,80),(950,160),(1100,265)]

# Palette taken from the i3/polybar rice. NOTE the rice's variable NAMES are
# stale: $gold there holds #1B3A6B, which is lapis. These are the real values.
LAPIS   = (0x1B,0x3A,0x6B)
GOLD    = (0xD9,0xAF,0x5C)
GOLD_HI = (0xF0,0xD2,0x8C)
FONT    = '/usr/share/fonts/dejavu/DejaVuSerif-Bold.ttf'
WORD    = 'ATHENADRIA'


def segment(im):
    H,W=im.shape[:2]; sw=600; sh=int(H*sw/W); s=sw/W
    small=cv2.resize(im,(sw,sh),interpolation=cv2.INTER_AREA)
    X=lambda f:int(f*sw); Y=lambda f:int(f*sh)
    pts=np.array(HAIRLINE,float)
    curve=np.interp(np.arange(sw),pts[:,0]*s,pts[:,1]*s)
    yy=np.arange(sh)[:,None]
    m=np.full((sh,sw),cv2.GC_PR_FGD,np.uint8)
    m[:Y(.66), :X(.12)]=cv2.GC_PR_BGD
    m[:Y(.63), :X(.045)]=cv2.GC_BGD
    m[Y(.70):, :X(.095)]=cv2.GC_BGD
    m[yy < curve[None,:]-15*s]=cv2.GC_BGD
    band=(yy > curve[None,:]+45*s)&(yy < Y(.22))
    m[band & (np.arange(sw)[None,:] > X(.14))]=cv2.GC_FGD
    m[Y(.26):Y(.72), X(.33):X(.78)]=cv2.GC_FGD
    m[Y(.90):,       X(.30):X(.90)]=cv2.GC_FGD
    cv2.grabCut(small,m,None,np.zeros((1,65),np.float64),np.zeros((1,65),np.float64),
                8,cv2.GC_INIT_WITH_MASK)
    fg=np.where((m==cv2.GC_FGD)|(m==cv2.GC_PR_FGD),255,0).astype(np.uint8)
    return largest(fg,sh,sw),H,W

def largest(fg,h,w):
    n,lab,st,_=cv2.connectedComponentsWithStats(fg,8)
    if n>1: fg=np.where(lab==1+np.argmax(st[1:,cv2.CC_STAT_AREA]),255,0).astype(np.uint8)
    ff=fg.copy(); cv2.floodFill(ff,np.zeros((h+2,w+2),np.uint8),(0,0),255)
    return fg|cv2.bitwise_not(ff)

def drop_background(im,mask):
    H,W=im.shape[:2]
    lab=cv2.cvtColor(im,cv2.COLOR_BGR2LAB).astype(np.float32)
    g=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY).astype(np.float32)
    mu=cv2.blur(g,(21,21)); sd=np.sqrt(np.maximum(cv2.blur(g*g,(21,21))-mu*mu,0))
    wall=np.concatenate([lab[100:1200,0:40].reshape(-1,3), lab[0:110,1350:W].reshape(-1,3),
                         lab[0:60,300:600].reshape(-1,3), lab[150:400,1300:W].reshape(-1,3)])
    dark=lab[1550:H,0:40].reshape(-1,3)
    hit=(((np.linalg.norm(lab-wall.mean(0),axis=2)<38)|
          (np.linalg.norm(lab-dark.mean(0),axis=2)<30)) & (sd<9)).astype(np.uint8)*255
    hit=cv2.morphologyEx(hit,cv2.MORPH_OPEN,np.ones((13,13),np.uint8))
    guard=np.zeros((H,W),np.uint8)
    guard[0:int(.45*H), int(.60*W):]=1; guard[0:int(.14*H),:]=1; guard[:,0:int(.12*W)]=1
    m=mask.copy(); m[(hit*guard)>0]=0
    m=largest((m>0).astype(np.uint8)*255,H,W)
    m=cv2.morphologyEx(m,cv2.MORPH_CLOSE,np.ones((21,21),np.uint8))
    m=cv2.GaussianBlur(m,(15,15),0)
    return cv2.threshold(m,127,255,cv2.THRESH_BINARY)[1]

def smooth(mask,win=WIN,N=1400):
    mk=cv2.GaussianBlur(mask,(41,41),0); _,mk=cv2.threshold(mk,120,255,cv2.THRESH_BINARY)
    mk=cv2.morphologyEx(mk,cv2.MORPH_CLOSE,np.ones((25,25),np.uint8))
    mk=cv2.morphologyEx(mk,cv2.MORPH_OPEN ,np.ones((19,19),np.uint8))
    cs,_=cv2.findContours(mk,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)
    c=max(cs,key=cv2.contourArea)[:,0,:].astype(np.float64)
    d=np.r_[0,np.cumsum(np.linalg.norm(np.diff(np.vstack([c,c[:1]]),axis=0),axis=1))]
    t=np.linspace(0,d[-1],N,endpoint=False)
    cc=np.column_stack([np.interp(t,d,np.r_[c[:,0],c[0,0]]),np.interp(t,d,np.r_[c[:,1],c[0,1]])])
    k=np.ones(win)/win; p=np.vstack([cc[-win:],cc,cc[:win]])
    cc=np.column_stack([np.convolve(p[:,0],k,'same')[win:-win],
                        np.convolve(p[:,1],k,'same')[win:-win]])
    out=np.zeros_like(mask); cv2.drawContours(out,[cc.round().astype(np.int32)],-1,255,cv2.FILLED)
    return out

def medallion(sm):
    H,W=sm.shape; cx,cy,R=CIRCLE[0]+PAD,CIRCLE[1],CIRCLE[2]
    pad=np.zeros((H,W+PAD),np.uint8); pad[:,PAD:]=sm
    circ=np.zeros_like(pad); cv2.circle(circ,(cx,cy),R,255,cv2.FILLED)
    fill=pad&circ
    ring=np.zeros_like(pad); cv2.circle(ring,(cx,cy),R-24,255,28)
    cut=lambda a:cv2.resize(a[cy-R:cy+R,cx-R:cx+R],(1024,1024),interpolation=cv2.INTER_AREA)
    return cut(fill),cut(ring)

def terminal_art(fill,ring,cols):
    rows=int(round(cols*0.5))*2
    f=cv2.resize(fill,(cols,rows),interpolation=cv2.INTER_AREA)>110
    r=cv2.resize(ring,(cols,rows),interpolation=cv2.INTER_AREA)>90
    cls=np.where(r,1,np.where(f,2,0)); lines=[]
    for y in range(0,rows,2):
        cur=0; s=''
        for x in range(cols):
            t,b=cls[y,x],(cls[y+1,x] if y+1<rows else 0)
            if   t==0 and b==0: ch,k=' ',cur
            elif t==b:          ch,k='█',t
            elif t and b:       ch,k='█',1
            elif t:             ch,k='▀',t
            else:               ch,k='▄',b
            if ch!=' ' and k!=cur: s+=f'${k}'; cur=k
            s+=ch
        lines.append(s.rstrip())
    return '\n'.join(lines)+'\n'

def _layers(sm,ring_out_px=None,out=1024):
    H,W=sm.shape; cx,cy,R=CIRCLE[0]+PAD,CIRCLE[1],CIRCLE[2]
    pad=np.zeros((H,W+PAD),np.uint8); pad[:,PAD:]=sm
    disc=np.zeros_like(pad); cv2.circle(disc,(cx,cy),R,255,cv2.FILLED)
    rw = 28 if ring_out_px is None else max(int(round(ring_out_px*(2*R)/out)),4)
    rm=np.zeros_like(pad); cv2.circle(rm,(cx,cy),R-rw//2-4,255,rw)
    crop=lambda a:cv2.resize(a[cy-R:cy+R,cx-R:cx+R],(1024,1024),interpolation=cv2.INTER_AREA)
    return (crop(pad&disc)>110),(crop(rm)>90)

def _wordmask(F,Rg,margin=0.82):
    """Largest horizontal box fully inside the silhouette and clear of the ring."""
    safe=F & ~cv2.dilate(Rg.astype(np.uint8),np.ones((30,30),np.uint8)).astype(bool)
    best=(0,None)
    for h in range(70,220,6):
        ok=np.ones((1024-h,1024),bool)
        for dy in range(h): ok&=safe[dy:1024-h+dy,:]
        for y in range(ok.shape[0]):
            row=np.r_[0,ok[y].astype(int),0]; d=np.diff(row)
            for s,e in zip(np.where(d==1)[0],np.where(d==-1)[0]):
                if (e-s)*h>best[0] and (e-s)>h*3: best=((e-s)*h,(s,y,e-s,h))
    bx,by,bw,bh=best[1]; target=int(bw*margin); size=10
    wd=lambda f,sp: sum(f.getbbox(c)[2]-f.getbbox(c)[0] for c in WORD)+sp*(len(WORD)-1)
    while size<400:
        if wd(ImageFont.truetype(FONT,size),int(size*0.10))>target: break
        size+=2
    size-=2; f=ImageFont.truetype(FONT,size); sp=int(size*0.10)
    im=Image.new('L',(1024,1024),0); d=ImageDraw.Draw(im)
    cap=f.getbbox('A')[3]-f.getbbox('A')[1]
    x=bx+(bw-wd(f,sp))//2; y=by+(bh-cap)//2-f.getbbox('A')[1]
    for c in WORD:
        d.text((x,y),c,font=f,fill=255); x+=f.getbbox(c)[2]-f.getbbox(c)[0]+sp
    return cv2.dilate((np.array(im)>128).astype(np.uint8),np.ones((3,3),np.uint8)).astype(bool)

def _render(F,Rg,T,out):
    D=np.zeros((1024,1024),np.uint8); cv2.circle(D,(512,512),511,255,cv2.FILLED)
    img=np.zeros((1024,1024,3),np.uint8)
    img[D>0]=LAPIS[::-1]
    img[F if T is None else (F & ~T)]=GOLD[::-1]
    img[Rg]=GOLD_HI[::-1]
    return cv2.resize(np.dstack([img,D]),(out,out),interpolation=cv2.INTER_AREA)

def _termart(sm,cols):
    """Raw-ANSI half-block art. The wordmark is overlaid as REAL CHARACTERS;
    never downsample the worded render into it - the letters smear to grey."""
    F,Rg=_layers(sm,2.4,cols)
    small=cv2.resize(_render(F,Rg,None,1024),(cols,cols),interpolation=cv2.INTER_AREA)
    bgr=small[:,:,:3]; a=small[:,:,3]>128
    rgb=lambda y,x:(int(bgr[y,x,2]),int(bgr[y,x,1]),int(bgr[y,x,0]))
    gold=np.zeros((cols,cols),bool)
    for y in range(cols):
        for x in range(cols):
            if a[y,x]:
                r,g,b=rgb(y,x); gold[y,x]= r>170 and b<140
    best=(0,None)
    for ry in range(0,cols,2):
        band=gold[ry]&gold[min(ry+1,cols-1)]
        run=np.r_[0,band.astype(int),0]; d=np.diff(run)
        for s,e in zip(np.where(d==1)[0],np.where(d==-1)[0]):
            if e-s>best[0]: best=(e-s,(ry,s,e))
    tw,(trow,ts,te)=best; lines=[]
    for ry in range(0,cols,2):
        out=''; x=0
        while x<cols:
            if ry==trow and tw>=len(WORD) and x==ts+(tw-len(WORD))//2:
                out+='\033[38;2;%d;%d;%dm\033[48;2;%d;%d;%dm%s'%(*LAPIS,*GOLD,WORD); x+=len(WORD); continue
            t=a[ry,x]; b=a[ry+1,x] if ry+1<cols else False
            if   not t and not b: out+='\033[0m '
            elif t and b:         out+='\033[38;2;%d;%d;%dm\033[48;2;%d;%d;%dm\u2580'%(*rgb(ry,x),*rgb(ry+1,x))
            elif t:               out+='\033[49m\033[38;2;%d;%d;%dm\u2580'%rgb(ry,x)
            else:                 out+='\033[49m\033[38;2;%d;%d;%dm\u2584'%rgb(ry+1,x)
            x+=1
        lines.append(out+'\033[0m')
    return '\n'.join(lines)+'\n'

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--outdir',
        default=os.path.dirname(os.path.abspath(__file__)))
    OUT=ap.parse_args().outdir
    im=cv2.imread(os.path.join(OUT,'src','source-photo.jpg'))
    if im is None: raise SystemExit('src/source-photo.jpg not found')
    H,W=im.shape[:2]
    small,_,_=segment(im)
    mask=cv2.resize(small,(W,H),interpolation=cv2.INTER_CUBIC)
    mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((15,15),np.uint8))
    mask=cv2.threshold(cv2.GaussianBlur(mask,(13,13),0),127,255,cv2.THRESH_BINARY)[1]
    mask=drop_background(im,mask)
    sm=smooth(mask)

    F,Rg=_layers(sm); T=_wordmask(F,Rg)
    # Wordmark only at 256+; below that it is unreadable and is dropped.
    for s in (1024,512,256):
        cv2.imwrite(f'{OUT}/athenadria-{s}.png',_render(F,Rg,T,s))
    for s,px in ((128,2.6),(64,2.2),(48,2.0),(32,2.0),(24,1.8),(22,1.8),(16,1.6)):
        f2,r2=_layers(sm,px,s)
        cv2.imwrite(f'{OUT}/athenadria-{s}.png',_render(f2,r2,None,s))
    # single-colour variants
    for s in (1024,512,256,128,64,48):
        if s>=256: m=cv2.bitwise_or((F&~T).astype(np.uint8)*255,Rg.astype(np.uint8)*255)
        else:
            f2,r2=_layers(sm,2.4,s); m=cv2.bitwise_or(f2.astype(np.uint8)*255,r2.astype(np.uint8)*255)
        r=cv2.resize(m,(s,s),interpolation=cv2.INTER_AREA)
        cv2.imwrite(f'{OUT}/athenadria-mono-{s}.png',np.dstack([np.zeros((s,s,3),np.uint8),r]))
        cv2.imwrite(f'{OUT}/athenadria-light-{s}.png',np.dstack([np.full((s,s,3),255,np.uint8),r]))
    def trace(b):
        cs,_=cv2.findContours(b.astype(np.uint8),cv2.RETR_CCOMP,cv2.CHAIN_APPROX_SIMPLE)
        return ' '.join('M '+' L '.join(f'{x} {y}' for x,y in c[:,0,:])+' Z'
                        for c in cs if cv2.contourArea(c)>=12)
    hx=lambda t:'#%02X%02X%02X'%t
    open(f'{OUT}/athenadria.svg','w').write(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="1024" height="1024">\n'
        '  <title>Athenadria</title>\n'
        f'  <circle cx="512" cy="512" r="511" fill="{hx(LAPIS)}"/>\n'
        f'  <path fill="{hx(GOLD)}" fill-rule="evenodd" d="{trace(F&~T)}"/>\n'
        f'  <path fill="{hx(GOLD_HI)}" fill-rule="evenodd" d="{trace(Rg)}"/>\n</svg>\n')
    cv2.imwrite(f'{OUT}/athenadria-photo-cutout.png',
                np.dstack([im,cv2.GaussianBlur(mask,(5,5),0)]))
    for c in (40,48):
        open(f'{OUT}/athenadria-logo-{c}.txt','w').write(_termart(sm,c))
    print('regenerated into',OUT)

if __name__=='__main__': main()
