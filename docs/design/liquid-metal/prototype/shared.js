'use strict';
const D=window.__MCR__;
const $=s=>document.querySelector(s);
let ctx,W=0,H=0,dpr=Math.min(window.devicePixelRatio||1,2),hover=null,LAST=null;
const clamp=(x,a=0,b=1)=>x<a?a:x>b?b:x;
const lerp=(a,b,u)=>a+(b-a)*u;
const sstep=(a,b,x)=>{const u=clamp((x-a)/(b-a));return u*u*(3-2*u)};
const ease=u=>{u=clamp(u);return u*u*u*(u*(u*6-15)+10)};
const easeOut=u=>1-Math.pow(1-clamp(u),3);
const money=n=>'$'+Math.round(n).toLocaleString('en-US');
const pct=(n,d=1)=>(n>=0?'+':'−')+Math.abs(n).toFixed(d)+'%';
const SECT={Technology:[143,178,255],'Communication Services':[169,155,255],'Consumer Cyclical':[242,143,184],'Consumer Defensive':[200,162,245],'Financial Services':[232,194,122],Healthcare:[95,216,208],Industrials:[214,186,150],Energy:[255,157,92],'Basic Materials':[184,201,106],Utilities:[121,210,242],'Real Estate':[228,139,214]};
const secRgb=s=>SECT[s]||[150,160,180];
const secCss=(s,a=1)=>{const c=secRgb(s);return `rgba(${c[0]},${c[1]},${c[2]},${a})`};
const UP='#34D399',DN='#F87171';
const CANDLE_UP='#E8EBF0',CANDLE_DN='#6A7078';
const FWB=46;

// ---------- Stocks
const stocks={};
D.cast.forEach((c,i)=>{
  const t=c[0],top=D.top[t];
  const s={t,score:c[1],sector:c[2],rank:i+1,lite:D.lite[t]};
  if(top){
    s.b=top.b;s.m50=top.m50;s.m200=top.m200;s.after=top.after;
    s.N=s.b.length;
    let lo=1e12,hi=-1e12,vm=0;
    for(const r of s.b){if(r[3]<lo)lo=r[3];if(r[2]>hi)hi=r[2];if(r[5]>vm)vm=r[5]}
    s.lo=lo;s.hi=hi;s.vm=vm||1;
    s.alo=Math.min(...s.after.map(r=>r[3]));s.ahi=Math.max(...s.after.map(r=>r[2]));
    s.months=[];let pm='';s.b.forEach((r,j)=>{const m=r[0].slice(5,7);if(m!==pm){if(pm)s.months.push([j,m]);pm=m}});
    s.fact=D.facts[t]||{};
  }
  stocks[t]=s;
});
const TR=D.trades.map(x=>{
  const v=x.shares*x.price,risk=(x.price-x.stop)*x.shares;
  const s=stocks[x.ticker];
  const a=s.after;
  let hit=null;for(const r of a){if(r[3]<x.stop){hit=r[0];break}}
  let tgt=null;for(const r of a){if(r[2]>=x.target){tgt=r[0];break}}
  const last=a[a.length-1];
  return {...x,side:'buy',v,risk,share:v/D.equity,rr:(x.target-x.price)/(x.price-x.stop),s,hit,tgt,last,since:(last[4]/x.price-1)*100};
});
const BYT=Object.fromEntries(TR.map(x=>[x.ticker,x]));
const totalRisk=TR.reduce((a,x)=>a+x.risk,0),totalV=TR.reduce((a,x)=>a+x.v,0);
const TOP50=D.cast.slice(0,D.depth).map(c=>stocks[c[0]]);

// ---------- Text
const allSent=D.reading.flatMap(r=>r.sentences);
const THOUGHTS=[allSent[0],allSent[1],allSent[2]];
const RISK=allSent[3];
const words=s=>s.split(/\s+/).length;
const readTime=(s,min=3)=>Math.max(min,words(s)/3.9+1.1);
let TKRE=new RegExp('\\b('+TR.map(x=>x.ticker).join('|')+')\\b','g');
const setPaint=ts=>{TKRE=ts.length?new RegExp('\\b('+ts.map(t=>t.replace(/[.\-]/g,'\\$&')).join('|')+')\\b','g'):/(?!)/g};
const paint=s=>{
  const esc=s.replace(/&/g,'&amp;').replace(/</g,'&lt;');
  return esc.replace(TKRE,m=>`<b>${m}</b>`);
};
const dateLabel=d=>{const m=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];return m[+d.slice(5,7)-1]+' '+(+d.slice(8,10))};
const MON={'01':'Jan','02':'Feb','03':'Mar','04':'Apr','05':'May','06':'Jun','07':'Jul','08':'Aug','09':'Sep','10':'Oct','11':'Nov','12':'Dec'};

// ---------- Drawing
function txt(s,x,y,font,color,align='left',base='alphabetic'){ctx.font=font;ctx.fillStyle=color;ctx.textAlign=align;ctx.textBaseline=base;ctx.fillText(s,x,y)}
const F={l:(sz,w=400)=>`${w} ${sz}px Geist`,m:(sz,w=400)=>`${w} ${sz}px "Monaspace Neon"`};
function niceStep(r,n){const e=Math.pow(10,Math.floor(Math.log10(r/n)));const f=r/n/e;return (f<1.5?1:f<3?2:f<7?5:10)*e}
function roundRect(x,y,w,h,r){ctx.beginPath();ctx.roundRect(x,y,w,h,r)}

function drawLiteTile(s,R,alpha){
  if(alpha<=.004)return;
  if(R.x+R.w<0||R.y+R.h<0||R.x>W||R.y>H)return;
  const L=s.lite;let lo=1e9,hi=-1e9;for(const v of L){if(v<lo)lo=v;if(v>hi)hi=v}
  ctx.globalAlpha=alpha;ctx.strokeStyle=secCss(s.sector,.9);ctx.lineWidth=1;ctx.lineJoin='round';
  ctx.beginPath();
  const n=L.length-1,pd=R.h*.12,hh=R.h-pd*2,rg=hi-lo||1;
  for(let i=0;i<=n;i++){const px=R.x+i/n*R.w,py=R.y+pd+(hi-L[i])/rg*hh;i?ctx.lineTo(px,py):ctx.moveTo(px,py)}
  ctx.stroke();ctx.globalAlpha=1;
}

function drawChart(s,R,o){
  // o: alpha, lod, m (marks), x (trade), label, since, focus
  const x=o.x,m=o.m,lod=o.lod,alpha=o.alpha;
  if(alpha<=.004||R.x+R.w<-4||R.y+R.h<-4||R.x>W+4||R.y>H+4)return;
  const hasM=!!(m&&x);
  const fw=hasM?m.fw:0;
  const sin=hasM?(o.since||0):0;
  ctx.save();
  ctx.globalAlpha=alpha;
  // Tile ground.
  const gnd=(o.ground==null?1:o.ground)*(1-sstep(0,.35,o.grow||0));
  if(gnd>0){ctx.fillStyle=`rgba(255,255,255,${.022*gnd})`;roundRect(R.x,R.y,R.w,R.h,4);ctx.fill()}
  ctx.beginPath();ctx.rect(R.x,R.y,R.w,R.h);ctx.clip();
  const pr=lerp(0,66,lod),pb=lerp(0,26,lod);
  const topPad=lerp(o.labelH||0,12,lod);
  const P={x:R.x,y:R.y,w:R.w-pr,h:R.h-pb};
  const vh=P.h*.11*lod;
  const y0=P.y+topPad,Ph=P.h-vh-topPad-lerp(2,6,lod);
  const N=s.N,totalBars=N+FWB*fw;const bw=P.w/totalBars;
  const X=i=>P.x+(i+.5)*bw;
  let lo=s.lo,hi=s.hi;
  if(hasM){const u=fw;lo=Math.min(lo,lerp(lo,x.stop,u));hi=Math.max(hi,lerp(hi,x.target,u));
    if(sin>0){lo=Math.min(lo,lerp(lo,s.alo,sin));hi=Math.max(hi,lerp(hi,s.ahi,sin))}}
  const pad=(hi-lo)*.06;lo-=pad;hi+=pad;
  const Y=p=>y0+(hi-p)/(hi-lo)*Ph;
  const xLast=P.x+N*bw;
  // Grid and axis.
  if(lod>.01){
    ctx.save();ctx.globalAlpha=alpha*lod;
    const st=niceStep(hi-lo,Math.max(3,Ph/72));
    ctx.lineWidth=1;ctx.strokeStyle='rgba(255,255,255,.055)';ctx.beginPath();
    const ticks=[];for(let v=Math.ceil(lo/st)*st;v<hi;v+=st){const yy=Math.round(Y(v))+.5;ctx.moveTo(P.x,yy);ctx.lineTo(P.x+P.w,yy);ticks.push([v,yy])}
    for(const mm of s.months){const xx=Math.round(P.x+mm[0]*bw)+.5;ctx.moveTo(xx,y0);ctx.lineTo(xx,P.y+P.h)}
    ctx.stroke();
    ctx.strokeStyle='rgba(255,255,255,.12)';ctx.beginPath();ctx.moveTo(P.x,P.y+P.h+.5);ctx.lineTo(P.x+P.w,P.y+P.h+.5);ctx.moveTo(P.x+P.w+.5,y0);ctx.lineTo(P.x+P.w+.5,P.y+P.h);ctx.stroke();
    const dec=st<1?2:st<10?(st%1?1:0):0;
    const tags=[];if(hasM){if(m.e>.01)tags.push(Y(x.price));if(m.s>.01)tags.push(Y(x.stop));if(m.t>.01)tags.push(Y(x.target))}
    if(!hasM||m.e<1)tags.push(Y(s.b[N-1][4]));
    for(const [v,yy] of ticks){if(tags.some(g=>Math.abs(g-yy)<17))continue;txt(v.toFixed(dec),P.x+P.w+9,yy,F.m(12.5),'#818CA0','left','middle')}
    for(const mm of s.months)txt(MON[mm[1]],P.x+mm[0]*bw+6,P.y+P.h+17,F.l(13),'#818CA0');
    if(hasM&&sin>.05){ctx.save();ctx.globalAlpha=alpha*lod*sin;const j=s.after.findIndex(r=>r[0].slice(5,7)==='11');if(j>=0)txt('Nov',P.x+(N+j)*bw+6,P.y+P.h+17,F.l(13),'#818CA0');ctx.restore()}
    if(hasM&&fw>.5&&s.after.length){ctx.save();ctx.globalAlpha=alpha*lod*sstep(.5,1,fw)*(1-sin);txt('Run',xLast+6,P.y+P.h+17,F.l(13),'#B3BCCB');ctx.restore()}
    ctx.restore();
  }
  // Zones sit under the price.
  if(hasM&&fw>.01){
    ctx.save();ctx.globalAlpha=alpha*fw;ctx.fillStyle='rgba(255,255,255,.016)';ctx.fillRect(xLast,P.y,P.x+P.w-xLast,P.h);
    ctx.globalAlpha=alpha*fw*lerp(.0,1,lod);ctx.strokeStyle='rgba(255,255,255,.16)';ctx.lineWidth=1;const hx=Math.round(xLast)+.5;ctx.beginPath();ctx.moveTo(hx,y0);ctx.lineTo(hx,P.y+P.h);ctx.stroke();
    ctx.restore();
    const ye=Y(x.price),ys=Y(x.stop),yt=Y(x.target);
    const a=ctx.globalAlpha;
    if(m.t>0){const yy=lerp(ye,yt,m.t);const gr=ctx.createLinearGradient(xLast,0,P.x+P.w,0);gr.addColorStop(0,'rgba(52,211,153,.26)');gr.addColorStop(1,'rgba(52,211,153,.09)');ctx.fillStyle=gr;ctx.fillRect(xLast,yy,P.x+P.w-xLast,ye-yy)}
    if(m.s>0){const yy=lerp(ye,ys,m.s);const gr=ctx.createLinearGradient(xLast,0,P.x+P.w,0);gr.addColorStop(0,'rgba(248,113,113,.28)');gr.addColorStop(1,'rgba(248,113,113,.1)');ctx.fillStyle=gr;ctx.fillRect(xLast,ye,P.x+P.w-xLast,yy-ye)}
    ctx.globalAlpha=a;
  }
  // Volume.
  if(vh>1){
    const c=sstep(1.2,2.4,bw);
    ctx.save();ctx.globalAlpha=alpha*lod*.34*c;
    const vb=P.y+P.h;const w=Math.max(1,Math.floor(bw*.62));
    for(const dir of [1,0]){ctx.fillStyle=dir?'#B4B9C2':'#555B64';ctx.beginPath();
      for(let i=0;i<N;i++){const r=s.b[i];if((r[4]>=r[1])!==!!dir)continue;const h=r[5]/s.vm*vh;ctx.rect(Math.round(X(i)-w/2),vb-h,w,h)}
      ctx.fill()}
    ctx.restore();
  }
  // Line and candles.
  const cand=sstep(2.2,3,bw);
  if(cand<1){
    const a=alpha*(1-cand);
    const rgb=secRgb(s.sector);
    ctx.save();ctx.globalAlpha=a;
    const col=`rgb(${rgb[0]},${rgb[1]},${rgb[2]})`;
    const trace=()=>{ctx.beginPath();for(let i=0;i<N;i++){const px=X(i),py=Y(s.b[i][4]);i?ctx.lineTo(px,py):ctx.moveTo(px,py)}};
    trace();ctx.lineTo(X(N-1),y0+Ph);ctx.lineTo(X(0),y0+Ph);ctx.closePath();
    const gr=ctx.createLinearGradient(0,y0,0,y0+Ph);gr.addColorStop(0,`rgba(${rgb[0]},${rgb[1]},${rgb[2]},.17)`);gr.addColorStop(1,`rgba(${rgb[0]},${rgb[1]},${rgb[2]},0)`);
    ctx.fillStyle=gr;ctx.fill();
    trace();ctx.lineJoin='round';ctx.lineWidth=lerp(1.1,1.6,clamp(R.w/500));ctx.strokeStyle=col;ctx.stroke();
    ctx.restore();
  }
  if(cand>0){
    ctx.save();ctx.globalAlpha=alpha*cand;
    const w=Math.max(1,Math.floor(bw*.64));const round=v=>Math.round(v*dpr)/dpr;
    const paintSet=(rows,base,up,dn)=>{
      for(const dir of [1,0]){
        ctx.beginPath();
        rows.forEach((r,j)=>{if((r[4]>=r[1])!==!!dir)return;const xx=round(X(base+j))+.5/dpr;ctx.moveTo(xx,Y(r[2]));ctx.lineTo(xx,Y(r[3]))});
        ctx.strokeStyle=dir?up:dn;ctx.lineWidth=1;ctx.stroke();
        ctx.fillStyle=dir?up:dn;ctx.beginPath();
        rows.forEach((r,j)=>{if((r[4]>=r[1])!==!!dir)return;const xx=round(X(base+j)-w/2),y1=Y(Math.max(r[1],r[4])),y2=Y(Math.min(r[1],r[4]));ctx.rect(xx,y1,w,Math.max(1,y2-y1))});
        ctx.fill();
      }
    };
    paintSet(s.b,0,CANDLE_UP,CANDLE_DN);
    ctx.restore();
  }
  // Moving averages.
  if(lod>.01){
    ctx.save();ctx.beginPath();ctx.rect(P.x,P.y,P.w,P.h);ctx.clip();ctx.globalAlpha=alpha*lod;ctx.lineWidth=1.25;ctx.lineJoin='round';
    const ma=(arr,col)=>{ctx.strokeStyle=col;ctx.beginPath();let st=false;for(let i=0;i<N;i++){if(arr[i]==null)continue;const px=X(i),py=Y(arr[i]);st?ctx.lineTo(px,py):ctx.moveTo(px,py);st=true}ctx.stroke()};
    ma(s.m200,'rgba(120,150,200,.6)');ma(s.m50,'rgba(214,190,140,.8)');
    ctx.restore();
  }
  // Levels.
  if(hasM&&fw>.01){
    const level=(price,col,amt,raw)=>{
      if(amt<=0)return;
      const yy=Math.round(Y(price))+.5,right=P.x+P.w;
      ctx.save();ctx.lineWidth=1;ctx.strokeStyle=col;ctx.globalAlpha=alpha*.42;
      ctx.setLineDash([3,4]);ctx.beginPath();ctx.moveTo(xLast,yy);ctx.lineTo(lerp(xLast,P.x,amt),yy);ctx.stroke();ctx.setLineDash([]);
      ctx.globalAlpha=alpha;ctx.lineWidth=lerp(1,1.6,clamp(R.w/500));ctx.beginPath();ctx.moveTo(xLast,yy);const hx=lerp(xLast,right,amt);ctx.lineTo(hx,yy);ctx.stroke();
      if(raw>0&&raw<1&&lod>.3){const g=ctx.createRadialGradient(hx,yy,0,hx,yy,16);g.addColorStop(0,col);g.addColorStop(1,'rgba(0,0,0,0)');ctx.globalAlpha=alpha*.85;ctx.fillStyle=g;ctx.fillRect(hx-16,yy-16,32,32)}
      ctx.restore();
    };
    level(x.stop,DN,m.s,m.raw.s);level(x.target,UP,m.t,m.raw.t);level(x.price,'#fff',m.e,m.raw.e);
    // Words inside the zones.
    const zw=P.x+P.w-xLast;
    const quiet=sin*(zw<140?1:0);
    if(zw>58&&quiet<1&&!o.noWords){
      const ye=Y(x.price),ys=Y(x.stop),yt=Y(x.target);
      const big=clamp(R.w/760);
      const pad=lerp(6,12,big);
      const nsz=Math.min(lerp(13.5,23,big),(zw-pad-3)/(6*.6)),lsz=lerp(12.5,14.5,big);
      const wordOn=lod>.5;
      const rx=P.x+P.w-pad;
      if(m.t>0&&ye-yt>nsz+6){
        ctx.save();ctx.globalAlpha=alpha*sstep(.5,1,m.t)*(1-quiet);
        const ty=yt+pad+nsz*.78;
        txt(pct((x.target/x.price-1)*100),rx,ty,F.m(nsz,500),'#7CF0C4','right');
        if(wordOn&&ye-yt>nsz+lsz+18)txt('Target',rx,ty+lsz+5,F.l(lsz),'rgba(190,245,222,.86)','right');
        ctx.restore();
      }
      if(m.s>0&&ys-ye>nsz+6){
        ctx.save();ctx.globalAlpha=alpha*sstep(.5,1,m.s)*(1-quiet);
        const by=ys-pad;
        txt(pct((x.stop/x.price-1)*100),rx,by,F.m(nsz,500),'#FFA3A3','right');
        if(wordOn&&ys-ye>nsz+lsz+18)txt('Stop',rx,by-nsz-3,F.l(lsz),'rgba(255,214,214,.86)','right');
        ctx.restore();
      }
    }
  }
  // What happened after the run.
  if(hasM&&sin>0&&cand>0){
    const shown=s.after.length*sin;const whole=Math.floor(shown);
    const rows=s.after.slice(0,Math.ceil(shown));
    ctx.save();ctx.globalAlpha=alpha*cand;
    const w=Math.max(1,Math.floor(bw*.64));
    rows.forEach((r,j)=>{
      const a=j<whole?1:shown-whole;
      const up=r[4]>=r[1];const col=up?'#FFFFFF':'#8A9099';
      ctx.globalAlpha=alpha*cand*a;ctx.strokeStyle=col;ctx.fillStyle=col;ctx.lineWidth=1;
      const xx=Math.round(X(N+j)*dpr)/dpr+.5/dpr;ctx.beginPath();ctx.moveTo(xx,Y(r[2]));ctx.lineTo(xx,Y(r[3]));ctx.stroke();
      const y1=Y(Math.max(r[1],r[4])),y2=Y(Math.min(r[1],r[4]));ctx.fillRect(Math.round(X(N+j)-w/2),y1,w,Math.max(1,y2-y1));
    });
    ctx.restore();
  } else if(hasM&&sin>0){
    ctx.save();ctx.globalAlpha=alpha;ctx.strokeStyle='#fff';ctx.lineWidth=1.3;ctx.lineJoin='round';ctx.beginPath();ctx.moveTo(X(N-1),Y(s.b[N-1][4]));
    const n=Math.ceil(s.after.length*sin);for(let j=0;j<n;j++)ctx.lineTo(X(N+j),Y(s.after[j][4]));ctx.stroke();ctx.restore();
  }
  LAST={P,xLast,Y,y0,Ph,bw,N};
  ctx.restore(); // clip
  // Axis tags draw outside the plot clip.
  if(lod>.05){
    ctx.save();ctx.globalAlpha=alpha*lod;
    const tag=(price,bg,fg,amt)=>{if(amt<=.01)return;const yy=Y(price);ctx.save();ctx.globalAlpha=alpha*lod*sstep(0,.4,amt);ctx.fillStyle=bg;roundRect(P.x+P.w+1,yy-11,61,22,3);ctx.fill();txt(price.toFixed(2),P.x+P.w+31.5,yy+.5,F.m(12.5,500),fg,'center','middle');ctx.restore()};
    const lastC=s.b[N-1][4];
    if(!hasM||m.e<1)tag(lastC,'#2A2C3C','#fff',1-(hasM?m.e:0));
    if(hasM){tag(x.stop,DN,'#1B0606',m.s);tag(x.target,UP,'#04170F',m.t);tag(x.price,'#fff','#0A0A12',m.e)}
    ctx.restore();
    // Legend.
    ctx.save();ctx.globalAlpha=alpha*sstep(.7,1,lod);
    ctx.font=F.l(14);const tx1='50-Day Average',tx2='200-Day Average';
    txt(tx1,P.x+10,y0+13,F.l(14),'#D6BE8C');txt(tx2,P.x+10+ctx.measureText(tx1).width+16,y0+13,F.l(14),'#8FA8D0');
    if(hasM&&m.e>.5&&m.t<=0){}
    ctx.restore();
  }
  // Entry word.
  if(hasM&&lod>.5&&m.e>.2){
    const ye=Y(x.price);ctx.save();ctx.globalAlpha=alpha*sstep(.5,1,m.e)*lod;
    txt('Entry',P.x+P.w-8,ye-7,F.l(14.5,500),'#fff','right');ctx.restore();
  }
  // Tile label.
  if(o.label>0){
    ctx.save();ctx.globalAlpha=alpha*o.label;
    const big=clamp((R.w-90)/320);
    const fs=lerp(12.5,20,big);
    const lx=R.x+lerp(6,12,big),ly=R.y+lerp(14,25,big);
    txt(s.t,lx,ly,F.l(fs,o.bold?600:500),o.bold?'#fff':'#D5DAE6');
    if(x&&o.share){ctx.font=F.l(fs,600);const tw=ctx.measureText(s.t).width;txt((x.share*100).toFixed(1)+'%',lx+tw+9,ly,F.m(fs*.8),'#B3BCCB')}
    else if(R.w>84){txt(s.score.toFixed(1),R.x+R.w-6,ly,F.m(11.5),'#818CA0','right')}
    if(x&&sin>.6){const c=x.since>=0?'#7CF0C4':'#FFA3A3';ctx.globalAlpha=alpha*o.label*sstep(.6,1,sin);txt(pct(x.since),R.x+R.w-lerp(6,12,big),ly,F.m(fs*.9,500),c,'right')}
    ctx.restore();
  }
  // Crosshair.
  if(o.hover&&lod>.9){
    const mx=hover.x,idx=Math.round((mx-P.x)/bw-.5);
    const rows=idx<N?s.b[idx]:s.after[idx-N];
    if(idx>=0&&rows&&(idx<N||sin>=1)&&mx<P.x+P.w){
      ctx.save();ctx.globalAlpha=alpha;ctx.strokeStyle='rgba(255,255,255,.3)';ctx.lineWidth=1;ctx.setLineDash([2,3]);
      const xx=Math.round(X(idx))+.5;ctx.beginPath();ctx.moveTo(xx,y0);ctx.lineTo(xx,P.y+P.h);ctx.stroke();ctx.setLineDash([]);
      const lab=`${dateLabel(rows[0])}   Open ${rows[1].toFixed(2)}   High ${rows[2].toFixed(2)}   Low ${rows[3].toFixed(2)}   Close ${rows[4].toFixed(2)}`;
      txt(lab,P.x+10,y0+34,F.m(13),'#fff');
      ctx.restore();
    }
  }
  ctx.restore();
}

