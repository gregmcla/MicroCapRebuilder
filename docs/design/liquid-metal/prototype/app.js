// ---------- Setup
const canvas=$('#gl'),ov=$('#ov');ctx=ov.getContext('2d');
const gl=canvas.getContext('webgl2',{antialias:false,alpha:false,powerPreference:'high-performance'});
const V={add:(a,b)=>[a[0]+b[0],a[1]+b[1],a[2]+b[2]],sub:(a,b)=>[a[0]-b[0],a[1]-b[1],a[2]-b[2]],s:(a,k)=>[a[0]*k,a[1]*k,a[2]*k],dot:(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2],cross:(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]],len:a=>Math.hypot(a[0],a[1],a[2]),norm:a=>{const l=Math.hypot(a[0],a[1],a[2])||1;return[a[0]/l,a[1]/l,a[2]/l]},mix:(a,b,u)=>[lerp(a[0],b[0],u),lerp(a[1],b[1],u),lerp(a[2],b[2],u)]};
const damp=(c,g,k,dt)=>lerp(c,g,1-Math.exp(-k*dt));
const dampV=(c,g,k,dt)=>{const u=1-Math.exp(-k*dt);c[0]+=(g[0]-c[0])*u;c[1]+=(g[1]-c[1])*u;c[2]+=(g[2]-c[2])*u;return c};
const hash=i=>{const s=Math.sin(i*91.7+17.3)*43758.5453;return s-Math.floor(s)};
const signMoney=n=>(n>=0?'+':'−')+'$'+Math.abs(Math.round(n)).toLocaleString('en-US');
function shader(t,src){const s=gl.createShader(t);gl.shaderSource(s,'#version 300 es\nprecision highp float;precision highp int;\n'+src);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)){const l=gl.getShaderInfoLog(s);console.error(l);throw new Error(l)}return s}
function prog(vs,fs){const p=gl.createProgram();gl.attachShader(p,shader(gl.VERTEX_SHADER,vs));gl.attachShader(p,shader(gl.FRAGMENT_SHADER,fs));gl.linkProgram(p);if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw new Error(gl.getProgramInfoLog(p));const u={};const n=gl.getProgramParameter(p,gl.ACTIVE_UNIFORMS);for(let i=0;i<n;i++){const a=gl.getActiveUniform(p,i);u[a.name.replace('[0]','')]=gl.getUniformLocation(p,a.name)}return{p,u}}
const FSQ='out vec2 v;void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);v=p;gl_Position=vec4(p*2.-1.,0,1);}';
const ENV=`
float box2(vec2 p,vec2 b,float s){vec2 d=abs(p)-b;return smoothstep(s,-s,max(d.x,d.y));}
vec3 env(vec3 d){
 vec3 c=mix(vec3(.006,.0065,.008),vec3(.034,.036,.042),smoothstep(-.7,.9,d.y));
 if(d.y>.05){vec2 p=d.xz/d.y;float b=box2(p-vec2(.1,-.25),vec2(1.0,.34),.3);c+=b*vec3(3.3,3.4,3.6)*(.45+.55*smoothstep(-.9,.7,p.x));}
 if(d.x<-.05){vec2 p=d.yz/-d.x;float b=box2(p-vec2(.1,.2),vec2(.9,.08),.07);c+=b*vec3(1.7,1.8,2.2);}
 if(d.x>.05){vec2 p=d.yz/d.x;float b=box2(p-vec2(-.1,.1),vec2(1.3,.2),.3);c+=b*vec3(.55,.68,1.05);}
 if(d.z>.1){vec2 p=d.xy/d.z;float b=box2(p-vec2(-.5,.55),vec2(.5,.05),.06);c+=b*vec3(1.2);}
 c+=vec3(.5,.42,.34)*.06*smoothstep(-.2,-.9,d.y);
 return c;}
vec3 aces(vec3 x){return clamp((x*(2.51*x+.03))/(x*(2.43*x+.59)+.14),0.,1.);}
`;
const BG=`in vec2 v;out vec4 o;uniform float t,a,sx,z;uniform vec3 tint;float h(vec2 p){return fract(sin(dot(p,vec2(12.9898,78.233)))*43758.5453);}
void main(){vec2 p=v*2.-1.;p.x-=sx;p.x*=a;float g=exp(-dot(p,p)*.62);vec3 c=mix(vec3(.0022,.0023,.0028),vec3(.0125,.0132,.0155)+tint*.022,g);o=vec4(pow(c,vec3(1./2.2))+(h(gl_FragCoord.xy+fract(t))-.5)/255.,1);}`;
const BV=`layout(location=0)in vec2 a;layout(location=1)in vec3 ip;layout(location=2)in vec2 is;layout(location=3)in vec2 ik;layout(location=4)in vec3 icc;uniform mat4 VW,PR;uniform float focus,aper;out vec2 q;out float core,gw,kind,ia,rad;out vec3 wp,ic;
void main(){vec4 vp=VW*vec4(ip,1);float z=-vp.z;kind=ik.x;ia=ik.y;ic=icc;float coc=kind>.5?0.:min(abs(z-focus)/max(z,.5)*aper,.6);float S=is.x+coc;core=is.x/S;rad=is.x;gw=is.y;q=a*2.;wp=ip;gl_Position=PR*vec4(vp.xy+a*2.*S,vp.z,1);}`;
const BF=ENV+`in vec2 q;in float core,gw,kind,ia,rad;in vec3 wp,ic;out vec4 o;uniform vec3 E,R,U,F;uniform vec4 PMS;uniform float t;
vec3 pmRefl(vec3 p,vec3 d,vec3 c){vec3 oc=PMS.xyz-p;float b=dot(oc,d);if(b<0.)return c;float dd=length(p+d*b-PMS.xyz);float disc=smoothstep(PMS.w,PMS.w*.9,dd);return mix(c,vec3(.012)+c*.15,disc)+vec3(.2)*smoothstep(PMS.w*.7,PMS.w,dd)*disc;}
void main(){float l=length(q);float aa=fwidth(l)*1.3;float a=smoothstep(1.,1.-aa,l);if(a<=.002)discard;
 vec3 rd=normalize(wp-E);
 if(kind>.5){vec3 n=vec3(q,sqrt(max(1.-l*l,0.)));vec3 N=normalize(R*n.x+U*n.y-F*n.z);
  float fr=.03+.97*pow(1.-n.z,4.2);vec3 r=reflect(rd,N);vec3 c=pmRefl(wp+N,r,env(r))*fr*1.15;
  vec3 inner=reflect(rd,-N);c+=env(inner)*.05*(1.-n.z);
  float rim=pow(l,16.)*.42+pow(l,3.)*.02;c+=mix(vec3(.82,.88,1.),ic,.8)*rim*(.5+.5*smoothstep(-1.,1.,dot(N,vec3(.2,1,.1))))*1.5;c+=ic*(.05+.2*l*l*l)*(.45+.55*smoothstep(-1.,1.,N.y));
  c*=1.+gw*1.2;c+=vec3(.12,.14,.18)*gw*pow(l,2.)*.5;
  float al=clamp(.07+.1*l*l+fr*.7+rim,0.,1.);vec3 col=pow(aces(c),vec3(1./2.2));o=vec4(col*a*ia,al*a*ia);return;}
 float sh=smoothstep(.5,.92,core);vec2 uv=q/max(core,.001);vec3 n=vec3(uv,sqrt(max(1.-dot(uv,uv),0.)));
 vec3 N=normalize(R*n.x+U*n.y-F*n.z);vec3 ph=wp*2.3+vec3(0,0,t*.16);N=normalize(N+.035*sin(ph.yzx*3.1+N*4.2+t*.4)*sh);
 vec3 r=reflect(rd,N);float nv=max(n.z,0.);float fc=.035+.965*pow(1.-nv,5.);
 vec3 e=pmRefl(wp+N*rad,r,env(r));
 vec3 tintD=mix(ic,ic*ic*1.15,.45);
 vec3 metal=e*tintD*1.9+tintD*(.022+.05*smoothstep(-.6,1.,N.y));
 vec3 flip=mix(ic,vec3(dot(ic,vec3(.33)))*1.1+ic.gbr*.5,.45);metal+=flip*.32*pow(1.-nv,2.6)*(.55+.45*smoothstep(-1.,1.,N.y));
 vec3 mir=mix(metal,e,fc);vec3 L=normalize(vec3(.26,.82,.5));mir+=vec3(1.9)*pow(max(dot(r,L),0.),340.);mir*=1.+gw*1.8;
 float ball=smoothstep(core,core-aa*1.5,l);
 vec3 bok=ic*.62*(1.+gw*5.);float rim=mix(.72,1.,smoothstep(.55,1.,l));
 vec3 col=mix(bok*rim,pow(aces(mir),vec3(1./2.2)),sh);float al=mix(a*clamp(core*core*2.2,.012,.6),ball,sh)*ia;
 o=vec4(col*al,al);}`;
const BLOB=ENV+`in vec2 v;out vec4 o;uniform vec3 E,R,U,F,uC,uVel;uniform float sy,tanF,asp,sx,t,uRad,uStr,pxs,uBound,uK;uniform vec4 uA[9];uniform vec4 uRip[2];uniform vec3 uOn;uniform vec4 uS[8];uniform vec3 uSC[8];uniform int uSN;
vec3 envS(vec3 p,vec3 d){vec3 c=env(d);for(int i=0;i<uSN;i++){vec4 s=uS[i];vec3 oc=s.xyz-p;float b=dot(oc,d);if(b<0.)continue;float dd=length(p+d*b-s.xyz);float disc=smoothstep(s.w,s.w*.94,dd);c=mix(c,c*.72+vec3(.004),disc*.8);c+=(uSC[i]*.5+.02)*smoothstep(s.w*.74,s.w,dd)*disc;}return c;}
float smin(float a,float b,float k){float h=max(k-abs(a-b),0.)/k;return min(a,b)-h*h*k*.25;}
float dot2(vec3 v){return dot(v,v);}
float armD(vec3 pos,int k){vec3 A=uA[k*3].xyz,B=uA[k*3+1].xyz,C=uA[k*3+2].xyz;float rB=uA[k*3].w,rM=uA[k*3+1].w,rT=uA[k*3+2].w;
 vec3 a=B-A,b=A-2.*B+C,c=a*2.,d=A-pos;float kk=1./(dot(b,b)+1e-6),kx=kk*dot(a,b),ky=kk*(2.*dot(a,a)+dot(d,b))/3.,kz=kk*dot(d,a);float res,tt;float p=ky-kx*kx,p3=p*p*p,q=kx*(2.*kx*kx-3.*ky)+kz,h=q*q+4.*p3;
 if(h>=0.){h=sqrt(h);vec2 x=(vec2(h,-h)-q)/2.;vec2 uv=sign(x)*pow(abs(x),vec2(1./3.));tt=clamp(uv.x+uv.y-kx,0.,1.);res=dot2(d+(c+b*tt)*tt);}
 else{float z=sqrt(-p),v=acos(clamp(q/(p*z*2.),-1.,1.))/3.,m=cos(v),n=sin(v)*1.732050808;vec2 tv=clamp(vec2(m+m,-n-m)*z-kx,0.,1.);float r1=dot2(d+(c+b*tv.x)*tv.x),r2=dot2(d+(c+b*tv.y)*tv.y);if(r1<r2){res=r1;tt=tv.x;}else{res=r2;tt=tv.y;}}
 float u=1.-tt,fB=u*u*u*u*u*u,fT=tt*tt*tt;fT=fT*fT*fT;float ph=fract(t*.42+float(k)*.37);float g1=tt-ph,g2=tt-fract(ph+.5);float pulse=(exp(-g1*g1*420.)+exp(-g2*g2*420.))*rM*.75;
 return (sqrt(res)-(rM+(rB-rM)*fB+(rT-rM)*fT+pulse))*.85;}
float map(vec3 p){vec3 q=p-uC;float pv=dot(q,uVel);vec3 pr=q-uVel*pv;float st=uStr;vec3 q2=pr*sqrt(st)+uVel*pv/st;float r=length(q2);vec3 d=q2/max(r,1e-4);
 float Rr=uRad*(1.+.028*sin(2.3*d.x+t*.7)+.024*sin(3.1*d.y-t*.55+1.)+.018*sin(4.2*d.z+t*.43)+.005*sin(7.*d.x+5.*d.y+t*1.1));
 for(int i=0;i<2;i++){vec4 rp=uRip[i];if(rp.w<3.2){float ang=acos(clamp(dot(d,rp.xyz),-1.,1.));float front=rp.w*2.2;Rr+=uRad*.032*exp(-rp.w*1.1)*sin((ang-front)*6.5)*smoothstep(1.3,0.,abs(ang-front+.4));}}
 float D=(r-Rr)*.72;
 for(int k=0;k<3;k++){if(uOn[k]>.001){D=smin(D,armD(p,k),uRad*uK);}}
 return D;}
vec3 nor(vec3 p){vec2 e=vec2(1,-1)*.0022;return normalize(e.xyy*map(p+e.xyy)+e.yyx*map(p+e.yyx)+e.yxy*map(p+e.yxy)+e.xxx*map(p+e.xxx));}
void main(){vec2 p=v*2.-1.;vec3 rd=normalize(F+R*(p.x-sx)*tanF*asp+U*(p.y-sy)*tanF);
 vec3 oc=E-uC;float b=dot(oc,rd),c=dot(oc,oc)-uBound*uBound,h=b*b-c;if(h<0.){o=vec4(0);return;}h=sqrt(h);float tt=max(-b-h,0.),tMax=-b+h;
 float md=1e9,hit=-1.,mt=tt;
 for(int i=0;i<84;i++){vec3 q=E+rd*tt;float d=map(q);float sz=pxs*tt;if(d<md){md=d;mt=tt;}if(d<sz*.35){hit=tt;break;}tt+=d;if(tt>tMax)break;}
 float cover=1.;float at=hit;
 if(hit<0.){float sz=pxs*mt;cover=smoothstep(sz*.9,0.,md);if(cover<=.003){o=vec4(0);return;}at=mt;}
 vec3 q=E+rd*at;vec3 n=nor(q);vec3 r=reflect(rd,n);float nv=max(dot(n,-rd),0.);float fr=.46+.54*pow(1.-nv,4.);
 vec3 col=envS(q,r)*fr+vec3(.004,.0045,.006);col+=vec3(.16,.175,.21)*pow(1.-nv,3.2)*(.55+.45*smoothstep(-1.,1.,n.y));col=pow(aces(col*1.05),vec3(1./2.2));o=vec4(col*cover,cover);}`;
const pBG=prog(FSQ,BG),pB=prog(BV,BF),pBlob=prog(FSQ,BLOB);
const emptyV=gl.createVertexArray();const fsq=()=>{gl.bindVertexArray(emptyV);gl.drawArrays(gl.TRIANGLES,0,3)};

// ---------- Data
const N=D.T.length,IDX=Object.fromEntries(D.T.map((t,i)=>[t,i]));
const FAR=new Float32Array(N*3),NEAR=new Float32Array(N*3);
for(let i=0;i<N;i++){const x=D.xyz[i*3],y=D.xyz[i*3+1],z=D.xyz[i*3+2];FAR[i*3]=x*.11;FAR[i*3+1]=y*.07;FAR[i*3+2]=z*.09-20;NEAR[i*3]=x*.066;NEAR[i*3+1]=y*.042;NEAR[i*3+2]=clamp(z*.04,-6,4)}
const mPos=FAR.slice(),mA=new Float32Array(N).fill(0),mG=new Float32Array(N),mS=new Float32Array(N).fill(.05),role=new Uint8Array(N);
const KEEP=new Set(D.T.slice(0,D.candidates));
const fib=(i,n)=>{const z=1-(2*i+1)/n,s=Math.sqrt(Math.max(0,1-z*z)),ph=i*2.399963;return[Math.cos(ph)*s,z,Math.sin(ph)*s]};
const ORDER=['asymmetric-catalyst-hunters','max','durablevalue','agenteconomy','paperworkarbitrage','unloved-microcap-cash-cows','max2'];
const DESKS=ORDER.map(id=>D.desks.find(d=>d.id===id)).filter(Boolean);
const maxEq=Math.max(...DESKS.map(d=>d.equity));
DESKS.forEach((d,k)=>{d.ang=(90+k*360/DESKS.length)*Math.PI/180;d.r=.48+.38*Math.sqrt(d.equity/maxEq);d.w=[0,0,0];d.o=[0,0,0];d.alpha=0;d.hov=0;d.paused=d.status!=='active';
 const maxV=Math.max(...d.pos.map(p=>p.v));const sorted=[...d.pos].sort((a,b)=>b.v-a.v);
 d.hs=sorted.map((p,i)=>{const f=fib(i,sorted.length);return{p,f,sz:.13+.34*Math.sqrt(p.v/maxV),w:[0,0,0],hov:0,a:0}});
 layoutRing(d.hs,0)});
function layoutRing(hs,sc){const n=hs.length;const inner=n<=12?n:Math.max(8,Math.min(9,Math.round(n*.36)));hs.forEach((h,i)=>{const ring=i<inner?0:1,m=ring?n-inner:inner,j=ring?i-inner:i;const a=-Math.PI/2+(j+(ring?.5:0))/m*Math.PI*2;const rx=ring?4.95:(n<=12?3.55:2.85),ry=ring?2.98:(n<=12?2.5:1.78);h.lay=[Math.cos(a)*rx,Math.sin(a)*ry+.08,-Math.sin(a)*.5]})}
const lin=h=>[1,3,5].map(i=>Math.pow(parseInt(h.slice(i,i+2),16)/255,2.2));
const STEEL=[.56,.57,.6];
const DESK_HUE={max:'#E9B44C','max2':'#3FC6EE','asymmetric-catalyst-hunters':'#E25FB8',durablevalue:'#3DD08E',agenteconomy:'#9B7CFF',paperworkarbitrage:'#FF7A5C','unloved-microcap-cash-cows':'#9A8E86'};
const DESK_TEXT={max:'#F4D08A','max2':'#8FDDF5','asymmetric-catalyst-hunters':'#F2A0D6',durablevalue:'#8FE6BD',agenteconomy:'#C4B2FF',paperworkarbitrage:'#FFB3A0','unloved-microcap-cash-cows':'#BDB5AF'};
const SEC_HUE={Technology:'#3F86FF','Communication Services':'#9163FF','Consumer Cyclical':'#FF4F97','Consumer Defensive':'#C574EA','Financial Services':'#F0AE25',Healthcare:'#1FC8B4',Industrials:'#D7843F',Energy:'#FF6F24','Basic Materials':'#A0C231',Utilities:'#33BDF0','Real Estate':'#E661CC'};
const secCol=s=>{if(!SEC_HUE[s])return STEEL;const c=lin(SEC_HUE[s]),g=(c[0]+c[1]+c[2])/3;return c.map(v=>lerp(g,v,.84))};
DESKS.forEach(d=>{d.col=lin(DESK_HUE[d.id]||'#AAB0BA');d.txt=DESK_TEXT[d.id]||'#f1f3f6';d.hs.forEach(h=>h.col=secCol(h.p.sec))});
DESKS.forEach(d=>{d.x=D.X.desks[d.id]||{};const W_=d.x.watch||[];const lo=Math.min(...W_.map(w=>w.s||0),99),hi=Math.max(...W_.map(w=>w.s||0),1);d.wl=W_.map((w,i)=>({p:{t:w.t,sec:w.sec,score:w.s,delta:w.d,src:w.src,add:w.add},isW:true,f:fib(i,W_.length),sz:.14+.26*clamp(((w.s||0)-lo)/Math.max(hi-lo,1)),w:[0,0,0],hov:0,a:0,col:secCol(w.sec)}));layoutRing(d.wl,0)});
const listOf=d=>ui.tab==='watch'?d.wl:d.hs;
const MCOL=new Array(N).fill(STEEL);D.cast.forEach(c=>{const i=IDX[c[0]];if(i!=null)MCOL[i]=secCol(c[2])});const deskById=id=>DESKS.find(d=>d.id===id);
const fleetEq=()=>DESKS.filter(d=>!d.paused).reduce((a,d)=>a+d.equity,0),fleetDay=()=>DESKS.filter(d=>!d.paused).reduce((a,d)=>a+d.day,0);
const liveStock={};
function sliceStock(rec,t,sector,i0,i1){const s={t,score:0,sector:sector||'',rank:0,b:rec.b.slice(i0,i1),m50:(rec.m50||[]).slice(i0,i1),m200:(rec.m200||[]).slice(i0,i1),after:[],fact:{}};s.N=s.b.length;let lo=1e12,hi=-1e12,vm=0;for(const r of s.b){if(r[3]<lo)lo=r[3];if(r[2]>hi)hi=r[2];if(r[5]>vm)vm=r[5]}s.lo=lo;s.hi=hi;s.vm=vm||1;s.alo=Infinity;s.ahi=-Infinity;s.months=[];let pm_='';s.b.forEach((r,j)=>{const m=r[0].slice(5,7);if(m!==pm_){if(pm_)s.months.push([j,m]);pm_=m}});return s}
function mkStock(t,sector){if(liveStock[t])return liveStock[t];const rec=D.held[t];if(!rec)return stocks[t]&&stocks[t].b?stocks[t]:null;return liveStock[t]=sliceStock(rec,t,sector,0,rec.b.length)}
function stockAt(t,date,sector){const rec=D.held[t];if(!rec)return mkStock(t,sector);const k=t+'@'+date;if(liveStock[k])return liveStock[k];let n=rec.b.length;while(n>0&&rec.b[n-1][0]>date)n--;if(n<8)n=rec.b.length;return liveStock[k]=sliceStock(rec,t,sector,Math.max(0,n-137),n)}
const RNG={'1M':22,'3M':64,'6M':127,'1Y':262};function rangeStock(s,k){if(!s||!RNG[k]||s.N<=RNG[k])return s;const c=s.t+'#'+k;if(liveStock[c])return liveStock[c];return liveStock[c]=sliceStock(s,s.t,s.sector,s.N-RNG[k],s.N)}

// ---------- State
const ui={view:'fleet',desk:null,stock:null,tr:null,hover:null,quick:null,open:null,review:false,today:true,tab:'book',pane:null};
const S={pz:0,z:0,mkt:0,sx:.24,dust:0,hud:1,fleetA:0,focus:13,intro:0,chart:0,chartKey:''};
const pm={c:[0,.1,0],goal:[0,.1,0],R:.01,Rg:1.2,vel:[0,0,1],str:1,pv:[0,0,0],arms:[0,1,2].map(i=>({on:0,reach:0,rg:0,p:[0,0,0],tgt:null,gap:.02,bulge:-1,bend:i?(i===1?-1:.6):1})),rip:[{d:[0,0,1],t:9},{d:[0,1,0],t:9}],ripI:0};
const RM=matchMedia('(prefers-reduced-motion: reduce)');const ripple=(d=[0,.15,1],k=0)=>{if(RM.matches)return;const r=pm.rip[pm.ripI++%2];r.d=V.norm(d);r.t=0};
let tNow=0,mx=0,my=0,cmx=0,cmy=0,ringA=0,ringV=0,fps=60;
const cam={E:[0,.3,13],C:[0,0,0],sx:.24};
let VW,PR,VP,R_,U_,F_;
function persp(f,a,n,fa,sx,sy=0){const t=1/Math.tan(f/2);return new Float32Array([t/a,0,0,0,0,t,0,0,-sx,-sy,(fa+n)/(n-fa),-1,0,0,2*fa*n/(n-fa),0])}
function lookM(e,c,u=[0,1,0]){let z=V.norm(V.sub(e,c)),x=V.norm(V.cross(u,z)),y=V.cross(z,x);return new Float32Array([x[0],y[0],z[0],0,x[1],y[1],z[1],0,x[2],y[2],z[2],0,-V.dot(x,e),-V.dot(y,e),-V.dot(z,e),1])}
function mulM(a,b){const o=new Float32Array(16);for(let c=0;c<4;c++)for(let r=0;r<4;r++)o[c*4+r]=a[r]*b[c*4]+a[4+r]*b[c*4+1]+a[8+r]*b[c*4+2]+a[12+r]*b[c*4+3];return o}
const FOV=.6;
function proj(p){const x=VP[0]*p[0]+VP[4]*p[1]+VP[8]*p[2]+VP[12],y=VP[1]*p[0]+VP[5]*p[1]+VP[9]*p[2]+VP[13],w=VP[3]*p[0]+VP[7]*p[1]+VP[11]*p[2]+VP[15];if(w<=.01)return null;return{x:(x/w*.5+.5)*W,y:(.5-y/w*.5)*H,w,s:H/(2*Math.tan(FOV/2)*w)}}
function resize(){const dpr_=Math.min(devicePixelRatio||1,2);W=innerWidth;H=innerHeight;canvas.width=Math.round(W*dpr_*.82);canvas.height=Math.round(H*dpr_*.82);ov.width=W*dpr_;ov.height=H*dpr_;ctx.setTransform(dpr_,0,0,dpr_,0,0);dpr=dpr_}
addEventListener('resize',resize);resize();
const wide=()=>W>=900;const camZ=()=>{if(narrow())return 24;const short=13*Math.max(1,720/H);if(ui.view==='fleet')return Math.max(short,5.6*H/(.309*(W-40))*.82);return Math.max(short,W>=900?5.6*H/(.309*(W-340)):5.6*H/(.309*(W-40)))};const narrow=()=>W<700;

// ---------- Instances
const STR=11,MAXI=N+DESKS.length+DESKS.reduce((a,d)=>a+d.hs.length+d.wl.length,0)+80;
const INST=new Float32Array(MAXI*STR),SORT=new Float32Array(MAXI*STR);let nI=0;const KEYS=new Float32Array(MAXI);const ORD=Array.from({length:MAXI},(_,i)=>i);
const vao=gl.createVertexArray(),ibuf=gl.createBuffer();
gl.bindVertexArray(vao);{const q=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,q);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-.5,-.5,.5,-.5,-.5,.5,.5,.5]),gl.STATIC_DRAW);gl.enableVertexAttribArray(0);gl.vertexAttribPointer(0,2,gl.FLOAT,false,0,0);gl.bindBuffer(gl.ARRAY_BUFFER,ibuf);gl.bufferData(gl.ARRAY_BUFFER,SORT,gl.DYNAMIC_DRAW);
 const setP=o=>{gl.vertexAttribPointer(1,3,gl.FLOAT,false,44,o);gl.vertexAttribPointer(2,2,gl.FLOAT,false,44,o+12);gl.vertexAttribPointer(3,2,gl.FLOAT,false,44,o+20);gl.vertexAttribPointer(4,3,gl.FLOAT,false,44,o+28)};[1,2,3,4].forEach(l=>{gl.enableVertexAttribArray(l);gl.vertexAttribDivisor(l,1)});setP(0);vao.setP=setP}gl.bindVertexArray(null);
const put=(p,size,glow,kind,col,alpha,bias=0)=>{if(alpha<=.003)return;const o=nI*STR;INST[o]=p[0];INST[o+1]=p[1];INST[o+2]=p[2];INST[o+3]=size;INST[o+4]=glow;INST[o+5]=kind;INST[o+6]=alpha;INST[o+7]=col[0];INST[o+8]=col[1];INST[o+9]=col[2];KEYS[nI]=(p[0]-cam.E[0])*F_[0]+(p[1]-cam.E[1])*F_[1]+(p[2]-cam.E[2])*F_[2]-bias;nI++};

// ---------- Run script
const THOUGHT=D.reading.flatMap(r=>r.sentences);
const readT=s=>Math.max(3.4,s.split(/\s+/).length/4+1);
let PICK=TR,RUN=null;const PEND={};const NOTES={};
const LEGACY_STEPS=[['Scoring','At 4.1 Min'],['Checking Stops','At 4.1 Min'],['PM Reading','At 7.0 Min'],['PM Deciding','At 9.0 Min'],['Plan Ready','At 10.6 Min']];
const VISIT=['RS','HCI','FRO','ASC','HAFN','VEON','SHOP'].filter(t=>stocks[t]);
const clock=ts=>{const m=String(ts||'').match(/T(\d\d):(\d\d)/);if(!m)return'';let h=+m[1];const ap=h>=12?'PM':'AM';h=h%12||12;return`${h}:${m[2]} ${ap}`};
const sentences=s=>String(s||'').replace(/…$/,'').split(/(?<=[.!?])\s+(?=[A-Z$^])/).filter(x=>x.length>14);
function legacyRun(){return{legacy:true,d:deskById('max'),label:'October 24 Run',dateL:'October 24',picks:TR,rej:[],flagged:[],flagSet:new Set(),cash:D.cash0,equity:D.equity,thesis:D.thesis.split('. ').slice(0,3).join('. ')+'.',lines:[THOUGHT[0],THOUGHT[2]],riskLine:THOUGHT[3],visit:VISIT,top:TOP50.map(s=>s.t),kept:D.candidates,steps:LEGACY_STEPS,si:{score:0,stops:1,read:2,pick:3,val:3,ready:4},fun:[['3,000','Read'],[fmtN(D.candidates),'Kept'],[String(D.depth),'Close Look'],['','Chosen']],funIdx:{score:0,stops:1,read:2,pick:3},intro:'Replaying MAX’s October 24 run. $5,583,991 in cash, nothing held.',scoreSay:['Reading 3,000 stocks and scoring every one.','497 score well enough to stay in the running.'],stopsSay:'No holdings to check stops on yet.',scoreN:3000,tile:[['$255,900','If 3 Tankers Stop, 4.6%']]}}
function recordedRun(d,mode){const x=d.x||{},tr=(x.tdet||{})[x.run];if(!tr)return null;const eq=d.equity,date=String(tr.ts).slice(0,10);const vOf=(t,a)=>(tr.val||[]).find(v=>v.t===t&&v.a===a);
 const mk=(b,side)=>{const v=vOf(b.t,side==='sell'?'SELL':'BUY'),sh=v&&v.sh||b.sh,px=v&&v.px||b.px,sec=secOf(b.t,d);const o={ticker:b.t,side,shares:sh,price:px,reason:b.why||'',sector:sec,val:v,v:sh*px,share:sh*px/eq,s:stockAt(b.t,date,sec),flag:(tr.flagged.find(f=>f.t===b.t)||{}).why};if(side==='buy'){o.stop=v&&v.stop||b.stop;o.target=v&&v.tgt||b.tgt;o.risk=Math.max(0,(px-o.stop)*sh);o.rr=(o.target-px)/Math.max(px-o.stop,.01)}return o};
 const ok=(b,a)=>{const v=vOf(b.t,a);return!v||v.ok!==false};
 const sells=mode==='buys'?[]:tr.sells.filter(b=>ok(b,'SELL')).map(b=>mk(b,'sell')),buys=mode==='sells'?[]:tr.buys.filter(b=>ok(b,'BUY')).map(b=>mk(b,'buy'));
 const picks=[...sells,...buys].filter(p=>IDX[p.ticker]!=null);
 const top=tr.cand.slice(0,50).map(c=>c.t).filter(t=>IDX[t]!=null);const visit=[...picks.map(p=>p.ticker).filter(t=>top.includes(t)),...top].filter((t,i,a)=>a.indexOf(t)===i).slice(0,7);
 const scoreOf=Object.fromEntries(tr.cand.map(c=>[c.t,c.s]));
 const by=n=>(tr.steps.find(q=>q.n===n)||{}).ms||0;const order=[['layer1_risk','Stops'],['watchlist_scoring','Scoring'],['ai_allocator_prompt','PM Reading'],['ai_allocator_call','PM Deciding'],['ai_allocator_validate','Validator']];let cum=0;const steps=order.map(([n,l])=>{cum+=by(n)+(n==='ai_allocator_validate'?by('ai_allocator_parse'):0);return[l,`At ${Math.max(cum/60000,.1).toFixed(1)} Min`]});steps.push(['Plan Ready',`At ${(tr.dur?tr.dur/60000:cum/60000).toFixed(1)} Min`]);
 const sen=sentences(tr.thesis);const cc=x.runCC||tr.cand.length;const held=tr.held??tr.reviewed??0;const cash=x.cash0==null?d.cash:x.cash0;const dateL=`${shortD(tr.ts)}, ${clock(tr.ts)}`;
 const modeL=mode==='buys'?'Buys Only':mode==='sells'?'Sells Only':'';
 return{d,tr,mode,label:`${shortD(tr.ts)} Run${modeL?`, ${modeL}`:''}`,dateL,picks,rej:(tr.val||[]).filter(v=>v.ok===false&&(mode==='full'||(mode==='buys'&&v.a==='BUY')||(mode==='sells'&&v.a==='SELL'))),flagged:tr.flagged,flagSet:new Set(tr.flagged.map(f=>f.t).filter(t=>IDX[t]!=null)),cash,equity:eq,thesis:tr.thesis,notes:tr.notes,lines:sen.slice(0,2).length?sen.slice(0,2):[tr.thesis||'No thesis was recorded for this run.'],riskLine:(tr.notes[0]&&tr.notes[0].h)||sen[2]||null,visit,top,scoreOf,kept:tr.scored,steps,si:{stops:0,score:1,read:2,pick:3,val:4,ready:5},fun:[[String(tr.reviewed??0),'Holdings Checked'],[fmtN(tr.scored||0),'Scored'],[fmtN(cc),'Given To The PM'],['','Chosen']],funIdx:{stops:0,score:1,read:2,pick:3},intro:`Replaying ${d.name}’s ${dateL} run${modeL?`, ${modeL.toLowerCase()}`:''}. ${money(cash)} in cash, ${held} held.`,scoreSay:[`Scoring the ${fmtN(tr.scored||0)} names on the board.`,cc>=(tr.scored||0)?`All ${fmtN(cc)} go to the PM.`:`The top ${fmtN(cc)} go to the PM.`],stopsSay:(tr.reviewed?`${tr.reviewed} holdings checked, none flagged.`:'No holdings to check stops on.'),scoreN:tr.scored||0,tile:[]}}
function buildRun(){const R=RUN,s=[];let t=0;const add=(k,dur,o={})=>{s.push({k,t0:t,t1:t+dur,dur,...o});t+=dur};
 add('out',3.2);if(R.legacy){add('score',9);add('stops',2.2)}else{add('stops',R.flagged.length?1.2+Math.min(R.flagged.length,4)*3:2.4);add('score',8)}
 add('read',R.lines.reduce((a,x)=>a+readT(x),0),{lines:R.lines});
 PICK.forEach((x,j)=>add('pick',4.8,{x,j}));
 if(!R.legacy)add('val',R.rej.length?4.6:2.2);
 if(R.riskLine)add('risk',readT(R.riskLine)+.6,{lines:[R.riskLine]});add('ready',4);
 if(PS.has('fail')){const cut=s.findIndex(q=>q.k==='pick');if(cut>0){s.splice(cut);t=s[s.length-1].t1;add('fail',60)}}
 return{S:s,t:0,T:t,paused:false,counted:0}}
let run=null;const sceneAt=()=>{for(let i=run.S.length-1;i>=0;i--)if(run.t>=run.S[i].t0)return run.S[i];return run.S[0]};
const DEC={};let armed=false,sent=false;const REASONS=['Thesis Weak','Size','Data Doubt','Timing','Other'];
const holdSlot=(j,r=1.62)=>{const a=(70+j/Math.max(PICK.length-1,1)*220)*Math.PI/180;return[Math.cos(a)*r,Math.sin(a)*r+.03,.45]};
const reviewSlot=j=>{const a=(70+j/Math.max(PICK.length,1)*360)*Math.PI/180;return[Math.cos(a)*3.15,Math.sin(a)*2.45+.05,-Math.sin(a)*.4]};
let topRing={};function buildTopRing(){const L=RUN?RUN.top:[];topRing={};L.forEach((tk,i)=>{const r2=i>=24;const m=r2?L.length-24:Math.min(24,L.length),j=r2?i-24:i;const a=-Math.PI/2+(j+(r2?.5:0))/m*Math.PI*2;const rx=r2?5.6:4.1,ry=r2?2.95:2.3;topRing[tk]=[Math.cos(a)*rx,Math.sin(a)*ry,-Math.sin(a)*.4]})}

// ---------- Actions
function setHover(k){ui.hover=k}
function enterDesk(d){if(ui.tr||ui.view!=='fleet')return;ui.tr={k:'enter',t:0,d};ui.desk=d;sfx('enter');ripple(V.sub(d.w,pm.c));renderUI()}
function exitDesk(){if(ui.tr||ui.view!=='desk')return;if(ui.lens&&ui.lens!=='size'){ui.lens='size';applyLens(ui.desk)}ui.tr={k:'exit',t:0,d:ui.desk};ui.stock=null;ui.tab='book';ui.pane=null;ui.modes=false;renderUI()}
function openStock(h){ui.stock={h,t:h.p.t,s:mkStock(h.p.t,h.p.sec),x:h.isW?null:{ticker:h.p.t,price:h.p.cost,stop:h.p.stop,target:h.p.tgt},at:tNow,rng:'6M'};ui.prev=ui.view;ui.view='stock';S.chart=0;sfx('open');ripple(V.sub(h.w,pm.c));renderUI()}
function openPick(x){ui.stock={pick:x,t:x.ticker,s:x.s,x:x.side==='buy'?x:null,at:tNow,rng:null};ui.prev='review';ui.view='stock';S.chart=0;renderUI()}
function closeStock(){const pv=ui.prev||'desk';ui.stock=null;ui.view=pv;renderUI()}
function jumpStep(i){if(!run||!RUN)return;const si=RUN.si;const k=Object.entries(si).filter(([a,b])=>b===i).map(([a])=>a);const sc=run.S.find(q=>k.includes(q.k));if(sc){run.t=sc.t0+.001;renderUI(true)}}
function applyRun(R){RUN=R;PICK=R.picks;setPaint(PICK.map(x=>x.ticker));role.fill(0);const keep=R.legacy?KEEP:new Set(D.T.slice(0,Math.min(R.kept||0,N)));for(let i=0;i<N;i++)if(keep.has(D.T[i]))role[i]=1;R.top.forEach(t=>{const i=IDX[t];if(i!=null){role[i]=2;if(!R.legacy)MCOL[i]=secCol(secOf(t,R.d))}});PICK.forEach(x=>{const i=IDX[x.ticker];if(i!=null){role[i]=3;if(!R.legacy)MCOL[i]=secCol(x.sector)}});(R.rej||[]).forEach(v=>{const i=IDX[v.t];if(i!=null&&role[i]!==3){role[i]=4;MCOL[i]=STEEL}});buildTopRing();const st=$('#steps');st.innerHTML=R.steps.map((q,i)=>`<div role="button" tabindex="0" data-step="${i}">${q[0]}<small>${q[1]}</small></div>`).join('');st.querySelectorAll('[data-step]').forEach(e=>{e.onclick=()=>jumpStep(+e.dataset.step);e.onkeydown=ev=>{if(ev.key==='Enter')e.click()}});st.classList.toggle('six',R.steps.length>5)}
function startRun(d,mode='full',which){const R=which==='oct24'?legacyRun():recordedRun(d,mode);if(!R){toast('No Recorded Run Exists For This Desk Yet');return}if(!R.picks.length){toast(mode==='buys'?'This Recorded Run Has No Buys':mode==='sells'?'This Recorded Run Has No Sells':'This Recorded Run Proposed No Trades');return}ui.pane=null;ui.tab='book';ui.modes=false;delete PEND[R.d.id];ui.desk=R.d;ui.stock=null;Object.keys(DEC).forEach(k=>delete DEC[k]);Object.keys(NOTES).forEach(k=>delete NOTES[k]);applyRun(R);ui.rsec=null;run=buildRun();ui.view='run';ui.tr=null;armed=false;sent=false;ui.res=null;ui.open=null;sfx('step');renderUI(true)}
function stopRun(){ui.rsec=null;say('');$('#steps').classList.remove('left');$('#facts').hidden=true;$('#facts')._k='';run=null;role.fill(0);ui.view='desk';ui.review=false;S.z=Math.max(S.z,.72);ripple();renderUI(true)}
function toReview(){ui.rsec=null;say('');run=null;ui.view='review';ui.review=true;ui.open=null;sfx('ready');ripple();renderUI(true)}
function backToday(){if(RUN&&ui.desk&&!sent&&!RUN.legacy)PEND[ui.desk.id]={R:RUN,dec:JSON.parse(JSON.stringify(DEC)),notes:{...NOTES}};else if(ui.desk)delete PEND[ui.desk.id];ui.review=false;role.fill(0);armed=false;sent=false;ui.res=null;ui.view='desk';ui.stock=null;S.z=Math.max(S.z,.72);ripple();renderUI(true)}
function resumeReview(d){const P=PEND[d.id];if(!P)return;Object.keys(DEC).forEach(k=>delete DEC[k]);Object.assign(DEC,JSON.parse(JSON.stringify(P.dec)));Object.keys(NOTES).forEach(k=>delete NOTES[k]);Object.assign(NOTES,P.notes);applyRun(P.R);ui.pane=null;ui.modes=false;ui.tab='book';ui.stock=null;ui.view='review';ui.review=true;armed=false;sent=false;ui.res=null;S.z=0;ripple();renderUI(true)}
function quick(k){if(ui.quick)return;ui.quick={k,t:0,i:-1};ui.jobDone=null;ripple();renderUI(true);if(0)toast('')}
function jobLine(){const q=ui.quick;if(!q)return'';const d=ui.desk,x=d&&d.x||{};if(q.k==='scan'){const r=(x.scan||{}).res||{};const u=clamp(q.t/2.9);return r.evaluated?`Evaluating ${fmtN(Math.round(u*r.evaluated))} Of ${fmtN(r.evaluated)}`:'Scanning The Universe'}if(q.k==='update'){const n=d&&d.hs.length||0;return`Updating Prices, ${Math.min(n,q.i+1)} Of ${n}`}const n=DESKS.filter(k=>!k.paused).length;return`Updating Prices, Desk ${Math.min(n,q.i+1)} Of ${n}`}
function quickDone(k){const d=ui.desk,x=d&&d.x||{};if(k==='scan'){const r=(x.scan||{}).res||{};ui.jobDone=d&&r.evaluated!=null?`Preview only, no scan ran. Last recorded scan: ${fmtN(r.evaluated)} evaluated, ${fmtN(r.discovered)} discovered, ${fmtN(r.total_active)} on the board.`:'Preview only, no scan ran.'}else if(k==='update'){const st=x.st||{};const pf=(st.price_failures||[]).length;ui.jobDone=st.timestamp?`Preview only, no prices changed. Last recorded update: ${clock(st.timestamp)}, ${pf?`${pf} quote exceptions`:'no quote exceptions'}.`:'Preview only, no update ran.'}else ui.jobDone=`Preview only, no prices changed. Last recorded update: ${D.X.at.slice(11)} ET.`;renderUI(true);if(ui.view==='fleet')setTimeout(()=>{ui.jobDone=null;renderUI(true)},6500)}
let toastT=0;function toast(s){if(!s)return;const e=$('#toast');e.textContent=s;e.classList.add('on');toastT=tNow+3.4}
function go(k){if(k.startsWith('jump:')){ui.modes=false;jump(k.slice(5));return}if(k.startsWith('ctl:')){ui.modes=false;openPane('ctl',{sub:k.slice(4),draft:{}});return}if(k.startsWith('pane:')){ui.modes=false;const n=k.slice(5);if(n==='settings'||n==='cmd'){go('ctl:'+n);return}if(n==='ops'||n==='status'){openPane('opsw',{sub:'system',all:true});return}const j={intel:'health',history:'record',wlist:'list'}[n]||n;if(SECS[j]&&depthOn()){jump(j);return}openPane(n);return}if(k.startsWith('tab:')){goTab(k.slice(4));return}if(k.startsWith('manage:')){const[,sb,bk]=k.split(':');if(sb==='reg'&&SECS.desks){jump('desks');return}openPane('manage',{sub:sb,bulk:bk||null});return}if(k==='fleetmanage'){ui.pane=null;ui.fleetAfter=true;exitDesk();return}if(k==='modes'){ui.modes=!ui.modes;renderUI(true);return}if(k.startsWith('mode:')){const m=k.slice(5);if(m==='oct24')startRun(ui.desk,'full','oct24');else startRun(ui.desk,m);return}if(k==='resume'){resumeReview(ui.desk);return}if(k==='sound'){toggleSound();return}if(k.startsWith('hr:')){ui.hr=k.slice(3);renderUI(true);return}if(k.startsWith('openp:')){const n=k.slice(6);if(SECS[n]&&depthOn())jump(n);else openPane(n);return}if(k==='resetdesk'){ui.pane=null;resetPreview(ui.desk);return}if(k.startsWith('trade:')){const[,s,t]=k.split(':');if(ui.view==='stock')closeStock();openPane('trade',{side:s,t});return}if(k==='fleet'){ui.pane=null;if(ui.view==='stock')closeStock();if(ui.view==='run')stopRun();if(ui.view==='review')backToday();exitDesk()}
 else if(k==='desk'){if(ui.view==='stock')closeStock()}
 else if(k==='analyze'){if(ui.desk)startRun(ui.desk,'full')}
 else if(k==='scan'||k==='update'||k==='updateall')quick(k);
 else if(k==='secs'){ui.rsec=ui.rsec?null:{tab:'run',q:''};renderUI(true)}else if(k==='back'){const sc=sceneAt();const i=run.S.indexOf(sc);const prev=run.t-sc.t0>1.5?sc:run.S[Math.max(0,i-1)];run.t=prev.t0+.001;renderUI(true)}else if(k.startsWith('step:')){jumpStep(+k.slice(5))}else if(k.startsWith('open:')){const dd=deskById(k.slice(5));if(dd){ui.pane=null;enterDesk(dd)}}else if(k.startsWith('rev:')){const dd=deskById(k.slice(4));if(dd){ui.pendTo=dd.id;enterDesk(dd)}}else if(k==='watchrun'){const dd=deskById('max2');if(dd){ui.afterEnter='analyze';enterDesk(dd)}}else if(k==='pause'){run.paused=!run.paused;renderUI(true)}
 else if(k==='skip'){const sc=sceneAt();run.t=sc.t1+.001;renderUI(true)}
 else if(k==='stop')stopRun();
 else if(k==='all'){PICK.forEach(x=>DEC[x.ticker]={d:'a'});armed=false;sfx('ok');renderUI(true)}
 else if(k==='arm'){armed=!armed;sent=false;renderUI(true)}
 else if(k==='commit'){if(armed){sent=true;armed=false;ui.res='filled';sfx('commit');ripple();renderUI(true)}}
 else if(k==='today')backToday()}
addEventListener('keydown',e=>{if(e.key==='Escape'){if(ui.pane){if(ui.pane.trace){ui.pane.trace=null;renderUI(true);return}closePane();return}if(ui.view==='stock')closeStock();else if(ui.view==='desk')exitDesk();else if(ui.view==='run')stopRun();else if(ui.view==='review')backToday()}if(e.key===' '&&ui.view==='run'&&e.target===document.body){e.preventDefault();go('pause')}if(ui.view==='desk'&&!ui.pane&&!/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)&&!e.metaKey&&!e.ctrlKey&&!e.altKey){const k={j:'jump:journal',i:'jump:health',o:'jump:record','/':'ctl:cmd'}[e.key.toLowerCase()];if(k){e.preventDefault();go(k)}}});

// ---------- DOM UI
let lastKey='';
const spark=c=>{if(!c||c.length<2)return'';const v=c.map(x=>typeof x==='number'?x:x[1]??x.v??x.e);const lo=Math.min(...v),hi=Math.max(...v),rg=hi-lo||1;const pts=v.map((y,i)=>`${(i/(v.length-1)*300).toFixed(1)},${(40-(y-lo)/rg*36).toFixed(1)}`).join(' ');return`<svg class="spark" viewBox="0 0 300 44" preserveAspectRatio="none" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="rgba(255,255,255,.62)" stroke-width="1.4" vector-effect="non-scaling-stroke"/></svg>`};
function renderUI(force){const v=ui.view,dn=ui.desk&&ui.desk.name;const key=[v,dn,ui.stock&&ui.stock.t,ui.tr&&ui.tr.k,run&&run.paused,force?Math.random():''].join('|');if(key===lastKey)return;lastKey=key;
 const crumbs=[];const fl=`<button data-go="fleet">Fleet</button>`,sl='<span class="sl">/</span>';
 if(v==='fleet'&&!ui.tr){}else{crumbs.push(fl);if(dn){crumbs.push(sl);if(v==='stock')crumbs.push(`<button data-go="desk">${dn}</button>`,sl,`<b>${ui.stock.t}</b>`);else if(v==='run'||v==='review')crumbs.push(`<b>${dn}, ${RUN?RUN.label:''}</b>`);else crumbs.push(`<b>${dn}</b>`)}}
 $('#crumbs').innerHTML=crumbs.join('');
 const hud=$('#hud');let h='';
 if(v==='fleet'&&ui.tr?.k!=='enter'){const bk=X.sys.book||{};const at=DESKS.filter(d=>!d.paused).reduce((a,d)=>a+(d.equity-(d.start||d.equity)),0);h=`<div class="hq" tabindex="0" aria-label="Fleet numbers"><h1 class="${at>=0?'pos':'neg'}">${signMoney(at)}</h1><div class="day ${fleetDay()>=0?'pos':'neg'}">${signMoney(fleetDay())}<span>Today</span></div></div><div class="hx"><div class="ytd"><span>Year To Date</span> <b>${fleetYtd()}</b></div><div class="acts"><button class="btn" data-go="updateall" ${ui.quick?'disabled':''}>${ui.quick&&ui.quick.k==='updateall'?'Updating…':'Update All'}</button><button class="btn" data-go="manage:bulk:scan">Scan All</button><button class="btn" data-go="manage:bulk:analyze">Analyze All</button></div><div class="acts a2"><button class="btn" data-go="manage:new">New Desk</button></div><div id="job" class="note">${ui.jobDone?esc(ui.jobDone):''}</div></div>`}
 else if(v==='desk'&&ui.tab==='watch'&&!ui.tr){const d=ui.desk,x=d.x||{},sc=x.scan||{},rs=sc.res||{};const held=(x.watch||[]).filter(w=>d.pos.some(q=>q.t===w.t)).length;h=`<div class="ey" style="color:${d.txt}">${esc(d.name)}, Watchlist</div><h1>${fmtN(x.total||0)}</h1><div class="day"><span style="margin:0">Names On The Board</span></div><dl><dt>Held On Board (Top 24)</dt><dd>${held}</dd><dt>Evaluated</dt><dd>${rs.evaluated==null?'Not Recorded':fmtN(rs.evaluated)}</dd><dt>Discovered</dt><dd>${rs.discovered==null?'Not Recorded':fmtN(rs.discovered)}</dd><dt>Active After Scan</dt><dd>${rs.total_active==null?'Not Recorded':fmtN(rs.total_active)}</dd><dt>Last Completed</dt><dd>${sc.at?`${shortD(sc.at)}, ${clock(sc.at)}`:'Not Recorded'}</dd></dl><div class="acts"><button class="btn" data-go="jump:list">Open List</button><button class="btn" data-go="scan">Scan</button></div><div class="note">The ring shows the top 24 scored names. Scores are discovery evidence, not PM recommendations.</div>`}
 else if(v==='desk'||ui.tr?.k==='enter'){const d=ui.desk;const x=d.x||{},st=x.st||{};const at=d.equity-d.start;const tot=d.pos.reduce((a,p)=>a+p.v,0)||1,secs={};d.pos.forEach(p=>{secs[p.sec||'Other']=(secs[p.sec||'Other']||0)+p.v});const secH=Object.entries(secs).sort((a,b)=>b[1]-a[1]).map(([s,v])=>`<span style="color:${s==='Other'?'#b4bac4':secCss(s)}">${s.replace('Consumer ','').replace('Communication Services','Communication').replace('Financial Services','Financials').replace('Basic Materials','Materials')} ${Math.round(v/tot*100)}%</span>`).join('');const P=PEND[d.id];const pmName=(X.models.find(m=>m.id===(x.cfg||{}).ai_model)||{}).label||(x.cfg||{}).ai_model||'';h=`<div class="ey" style="color:${d.txt}">${esc(d.name)}${(d.deskStatus||d.status)==='incubating'?', Incubating':d.paused?', Paused':''}</div><div class="hnum" tabindex="0"><h1>${money(d.equity)}</h1><div class="day ${d.day>=0?'pos':'neg'}">${signMoney(d.day)}<span>Today</span></div><div class="hmore">${deskDetails(d)}</div></div>${deskChart(d)}${deskStatus(d)[1]?`<div class="stl amb">${esc(deskStatus(d)[0])}</div>`:''}${lensHtml(d)}${P?`<div class="acts"><button class="btn pri" data-go="resume">Resume Review, ${P.R.picks.length} Trade${P.R.picks.length===1?'':'s'}</button></div>`:''}<div class="acts"><button class="btn ${P?'':'pri'}" data-go="analyze">Analyze</button><button class="btn sm2" data-go="modes" aria-label="Analyze mode" aria-expanded="${!!ui.modes}">Mode</button><button class="btn" data-go="scan" ${ui.quick?'disabled':''}>${ui.quick&&ui.quick.k==='scan'?'Scanning…':'Scan'}</button><button class="btn" data-go="update" ${ui.quick?'disabled':''}>${ui.quick&&ui.quick.k==='update'?'Updating…':'Update'}</button></div><div id="job" class="note">${ui.jobDone?esc(ui.jobDone):''}</div>${ui.modes?`<div class="acts a2"><button class="btn" data-go="analyze">Full</button><button class="btn" data-go="mode:buys">Buys Only</button><button class="btn" data-go="mode:sells">Sells Only</button>${d.id==='max'?'<button class="btn" data-go="mode:oct24">October 24 Run</button>':''}</div>`:''}${d.preview?`<div class="note">This desk has preview changes that aren’t saved. <button class="lnk" data-go="resetdesk">Reset</button></div>`:''}`}
 hud.innerHTML=h;hud.classList.toggle('off',!h);hud.classList.toggle('fl',v==='fleet'&&ui.tr?.k!=='enter');hud.classList.toggle('open',v==='fleet'&&!!(ui.quick||ui.jobDone));
 const ctl=$('#ctl');ctl.innerHTML=v==='run'?`<button class="btn" data-go="secs" aria-pressed="${!!ui.rsec}">Securities</button><button class="btn" data-go="back">Back</button><button class="btn" data-go="pause">${run.paused?'Resume':'Pause'}</button><button class="btn" data-go="skip">Skip Ahead</button><button class="btn" data-go="stop">Stop</button>`:ui.bulk&&v==='fleet'?`<span class="bcon">${esc(ui.bulk.label)}, ${Math.min(ui.bulk.at,ui.bulk.n)}/${ui.bulk.n}</span>`:v==='stock'?`${ui.prev!=='review'&&!narrow()?`<button class="btn" data-go="trade:buy:${ui.stock.t}">Manual Buy</button>${ui.stock.h&&!ui.stock.h.isW?`<button class="btn" data-go="trade:sell:${ui.stock.t}">Manual Sell</button>`:''}`:''}<button class="btn" data-go="desk">Close</button>`:'';
 const steps=$('#steps');steps.classList.toggle('on',v==='run');$('#fun').classList.toggle('on',v==='run');
 const tabsEl=$('#tabs');const dv=(v==='desk'||v==='fleet')&&!ui.tr;if(dv){const L=NAV[v];const h_=L.map(([k,l])=>`<button data-go="${k}" aria-current="false">${l}</button>`).join('');if(tabsEl._h!==h_){tabsEl.innerHTML=h_;tabsEl._h=h_}}else{tabsEl.innerHTML='';tabsEl._h=''}drawStrip();
 const pn=$('#panel');const winOn=!!(ui.pane&&(v==='desk'||v==='fleet'));pn.classList.toggle('win',winOn);$('#scrim').hidden=!winOn;if(v==='run'&&ui.rsec){pn.hidden=false;pn.classList.remove('wide');renderRSec(pn)}else if(v==='review'){pn.hidden=false;pn.classList.remove('wide');renderReview(pn)}else if(winOn){pn.hidden=false;renderPane(pn)}else{pn.hidden=true;pn.innerHTML='';pn.classList.remove('wide')}{const nm=$('#nextm');if(nm){if(v==='fleet'&&!ui.tr){const nx=nextMove();nm.hidden=false;nm.innerHTML=`<span>${esc(nx[0]).replace(/([−+]\$[\d,]+)/,'<i class="nb">$1</i>')}</span>${nx[1]?`<button class="lnk" data-go="${nx[2]}">${nx[1]}</button>`:''}`;nm.classList.toggle('quiet',!nx[1])}else nm.hidden=true}}
 const f=$('#facts');if(v!=='run'){f.hidden=true;f._k=''}const ins=$('#inspect');if(v==='stock'){ins.hidden=false;renderInspect(ins)}else{ins.hidden=true;ins.innerHTML='';ins._k=''}const snd=$('#snd');if(snd){snd.textContent=soundOn?'Sound On':'Sound Off';snd.setAttribute('aria-pressed',soundOn)}
 renderDepth(force);document.querySelectorAll('[data-lens]').forEach(b=>b.onclick=()=>setLens(b.dataset.lens));document.querySelectorAll('[data-go]').forEach(b=>b.onclick=e=>{if(b.tagName==='A')e.preventDefault();go(b.dataset.go)});}
const fact=(b,s,c)=>`<div><b${c?` class="${c}"`:''}>${b}</b><span>${s}</span></div>`;
const chartGeom=r=>{const x=narrow()?16:W*.41;if(!r&&ui.stock&&ui.stock.chY){const y=ui.stock.chY;return{x,y,w:W-x-32,h:Math.max(200,H-y-62)}}const y=118;return{x,y,w:W-x-32,h:Math.max(180,H-y-(r?(r.length>200?196:172):178))}};
function stockFacts(){const st=ui.stock;if(st.pick){const x=st.pick;if(x.side==='sell')return fact(fmtN(x.shares),'Shares To Sell')+fact(money(x.v),'Proceeds')+fact('$'+x.price.toFixed(2),'Price');return fact(x.shares.toLocaleString('en-US'),'Shares To Buy')+fact(money(x.v),'Size')+fact('$'+x.price.toFixed(2),'Entry')+fact('$'+x.stop.toFixed(2),'Stop')+fact('$'+x.target.toFixed(2),'Target')+fact(money(x.risk),'Loss If Stopped')}const p=st.h.p;if(st.h.isW){const held=ui.desk.pos.some(q=>q.t===p.t);return fact((p.score??0).toFixed(1),'Score')+fact((p.delta>=0?'+':'−')+Math.abs(p.delta??0).toFixed(1),'Score Change')+fact(esc(p.sec||'Unknown'),'Sector')+fact(esc((p.src||'').replace(/_/g,' ').toLowerCase().replace(/\b./g,c=>c.toUpperCase())),'Discovery Source')+fact(shortD(p.add),'Added')+fact(held?'Held':'Not Held','On This Desk')}const dist=(p.px/p.stop-1)*100;const qd=(ui.desk.x.P||{})[p.t]&&ui.desk.x.P[p.t].q;return (qd&&qd.day!=null?fact(signMoney(qd.day),`Today, ${pct(qd.dayp||0)}`,qd.day>=0?'pos':'neg'):'')+fact(signMoney(p.pnl),`Open P&amp;L, ${pct(p.pp)}`,p.pnl>=0?'pos':'neg')+fact(money(p.v),`${p.sh.toLocaleString('en-US')} Shares`)+fact('$'+p.cost.toFixed(2),'Entry')+fact('$'+p.px.toFixed(2),'Price')+fact('$'+p.stop.toFixed(2),dist<0?`Stop, Price Is ${Math.abs(dist).toFixed(1)}% Below`:`Stop, ${dist.toFixed(1)}% Away`)+fact('$'+p.tgt.toFixed(2),'Target')}
const isDone=x=>{const d=DEC[x.ticker];return d&&(d.d==='a'||(d.d==='r'&&d.reason))};
const feas=()=>{const ap=PICK.filter(x=>DEC[x.ticker]&&DEC[x.ticker].d==='a');const sold=ap.filter(x=>x.side==='sell').reduce((a,x)=>a+x.v,0),bought=ap.filter(x=>x.side!=='sell').reduce((a,x)=>a+x.v,0);const after=RUN.cash+sold-bought;return{ap,sold,bought,after,short:after<0?-after:0}};
const EVL={CITED_NOT_PROVEN:'Cited, Not Proven',PROVEN:'Proven',VERIFIED:'Verified',NOT_REQUIRED:'Not Required'};const titleWords=s=>String(s||'').toLowerCase().replace(/_/g,' ').replace(/\b./g,c=>c.toUpperCase());
function renderReview(pn){const R=RUN;const scroll=pn.querySelector('.pscroll');const st=scroll?scroll.scrollTop:0;
 if(sent){pn.innerHTML=reviewResult();wireResult(pn);return}
 const nd=PICK.filter(isDone).length,all=nd===PICK.length,F=feas();const allA=F.ap.length===PICK.length;const sells=PICK.filter(x=>x.side==='sell'),buys=PICK.filter(x=>x.side!=='sell');
 const tag=x=>{const d=DEC[x.ticker];return d?(d.d==='a'?'<em class="a">Approved</em>':d.reason?`<em class="r">Rejected</em>`:'<em class="n">Needs Reason</em>'):'<em>Undecided</em>'};
 const row=x=>{const op=ui.open===x.ticker,d=DEC[x.ticker];const sl=x.side==='sell';const ev=x.val&&x.val.ev;return`<div class="rw" data-row="${x.ticker}"><button class="hd" data-tog="${x.ticker}" aria-expanded="${op}"><b>${x.ticker}</b><span class="m">${sl?'Sell ':''}${money(x.v)}, ${(x.share*100).toFixed(1)}%</span>${tag(x)}</button>${op?`<div class="bd"><div class="lv">${sl?`<span><i>Shares</i> ${fmtN(x.shares)}</span><span><i>Price</i> $${x.price.toFixed(2)}</span>`:`<span><i>Entry</i> $${x.price.toFixed(2)}</span><span><i>Stop</i> $${x.stop.toFixed(2)}</span><span><i>Target</i> $${x.target.toFixed(2)}</span>`}</div>${x.flag?`<p class="lead" style="margin:0 0 8px"><b style="color:var(--amber);font-weight:600">Flagged</b> ${esc(x.flag)}</p>`:''}${paint(x.reason)}${x.val&&x.val.mods?`<p class="lead"><b>Validator Changed It</b> ${esc(x.val.mods)}</p>`:''}${ev&&ev.st?`<p class="lead"><b>Mandate Check</b> ${esc(EVL[ev.st]||titleWords(ev.st))}${ev.why&&ev.why.length?`, ${esc(ev.why.map(titleWords).join(', '))}`:''}</p>`:''}<div class="dec"><button class="btn ${d&&d.d==='a'?'onA':''}" data-d="a" data-x="${x.ticker}">${d&&d.d==='a'?'Approved':'Approve'}</button><button class="btn ${d&&d.d==='r'?'onR':''}" data-d="r" data-x="${x.ticker}">${d&&d.d==='r'?'Rejected':'Reject'}</button><button class="btn" data-chart="${x.ticker}">Chart</button></div>${d&&d.d==='r'?`<div class="chips">${REASONS.map(r=>`<button class="chip ${d.reason===r?'on':''}" data-r="${r}" data-x="${x.ticker}">${r}</button>`).join('')}</div>`:''}<label class="fld"><span>Note (Optional)</span><input data-note="${x.ticker}" value="${esc(NOTES[x.ticker]||'')}" autocomplete="off"></label></div>`:''}</div>`};
 const buyV=buys.reduce((a,x)=>a+x.v,0),sellV=sells.reduce((a,x)=>a+x.v,0),riskV=buys.reduce((a,x)=>a+(x.risk||0),0);
 const tiles=[...(sells.length?[[money(sellV),`Proceeds, ${(sellV/R.equity*100).toFixed(1)}%`]]:[]),...(buys.length?[[money(buyV),`Invested, ${(buyV/R.equity*100).toFixed(1)}%`],[money(riskV),`If Every Stop Hits, ${(riskV/R.equity*100).toFixed(1)}%`]]:[]),...R.tile].slice(0,3);
 const session=(R.d.x&&R.d.x.st&&R.d.x.st.session_status)||'';const closed=!PS.has('open')&&session&&session!=='regular'&&session!=='regular_hours'&&session!=='open';
 const blocker=PS.has('feas')?`<div class="blocker" role="alert"><b>Feasibility Check Unavailable, Execution Remains Locked</b><p>The engine preview did not return successfully. Your decisions are still saved, but this console will not arm execution without a fresh feasibility result.</p></div>`:F.short>0&&F.ap.length?`<div class="blocker" role="alert"><b>Infeasible, Execution Can’t Be Armed</b><p>Approved buys need ${money(F.short)} more than the ${money(R.cash+F.sold)} available.</p><div class="row3">${F.ap.some(x=>x.side!=='sell')?'<button class="btn" data-fx="small">Reject The Smallest Buy</button>':''}${sells.some(x=>DEC[x.ticker]&&DEC[x.ticker].d==='r')?'<button class="btn" data-fx="sells">Re-Approve Sells</button>':''}</div></div>`:'';
 pn.innerHTML=`<div class="pscroll"><h2>${PICK.length===1?'One Trade':`${PICK.length} Trades`} To Review</h2><div class="sub">${esc(R.d.name)}, proposed ${esc(R.dateL)}. Recorded run, nothing here is sent.</div>${(()=>{const q=sentences(R.thesis||'');return q.length>1?`<p class="thes">${paint(q[0])}</p><details class="dt"><summary>The PM’s Full Thesis</summary><p>${paint(q.slice(1).join(' '))}</p></details>`:`<p class="thes">${paint(R.thesis||'')}</p>`})()}${bookAfter(R,F)}${R.notes&&R.notes.length?`<details class="dt"><summary>What The PM Is Watching, ${R.notes.length}</summary>${R.notes.map(n=>`<p><b>${esc(n.s)}</b> ${esc(n.h)}${n.w?` <i>Watching: ${esc(n.w)}</i>`:''}</p>`).join('')}</details>`:''}${closed?`<details class="dt"><summary>Market Closed, Decide Now And Execute Later</summary><p>Record decisions freely; they are saved with the batch. Arm Execution and Commit Execution unlock when the execution window opens; prices revalidate at commit either way. This preview lets you try Commit anyway.</p></details>`:''}<div class="tot" style="grid-template-columns:repeat(${tiles.length},1fr)">${tiles.map(t=>`<div><b>${t[0]}</b><span>${t[1]}</span></div>`).join('')}</div>
 ${sells.length?`<h3>Sells First</h3><p class="lead" style="margin-top:0">They fund the buys.</p>${sells.map(row).join('')}`:''}${buys.length?`<h3>Buys</h3>${sells.length?'<p class="lead" style="margin-top:0">Funded by the sells you approve.</p>':''}${buys.map(row).join('')}`:''}
 ${R.rej.length?`<h3>Validator Rejected</h3><p class="lead" style="margin-top:0">These never reached you.</p>${R.rej.map(v=>`<div class="rw"><div class="hd" style="cursor:default"><b>${esc(v.t)}</b><span class="m">${esc(titleWords(v.a))} ${v.sh?fmtN(v.sh):''}</span><em class="r">Stopped</em></div><div class="bd">${esc(v.rej||'No reason was recorded.')}</div></div>`).join('')}`:''}</div>
 <div class="pfoot">${blocker}<button class="btn" data-go="all" ${allA?'disabled':''}>${allA?'All Approved':PICK.length===1?'Approve':`Approve All ${PICK.length}`}</button><div class="rown"><span>${nd} Of ${PICK.length} Decided</span><span>Cash After <b class="${F.after<0?'neg':''}">${F.after<0?'−':''}${money(Math.abs(F.after))}</b></span></div><div class="armrow"><span>Arm Execution</span><button class="sw ${armed?'on':''}" role="switch" aria-checked="${armed}" aria-label="Arm execution" ${all&&!F.short&&!PS.has('feas')?'':'disabled'} data-go="arm"></button></div><button class="btn ${armed?'pri':''}" ${armed?'':'disabled'} data-go="commit">${F.short?'Fix The Shortfall To Enable Arming':!all?`Decide All ${PICK.length} To Enable Arming`:armed?`Commit: ${F.ap.length} Approved, ${nd-F.ap.length} Rejected`:'Arm Execution To Enable Commit'}</button></div>`;
 const ns=pn.querySelector('.pscroll');if(ns)ns.scrollTop=st;
 pn.querySelectorAll('[data-tog]').forEach(b=>b.onclick=()=>{ui.open=ui.open===b.dataset.tog?null:b.dataset.tog;ui.reviewHover=b.dataset.tog;renderUI(true)});
 pn.querySelectorAll('[data-row]').forEach(b=>{b.onmouseenter=()=>ui.reviewHover=b.dataset.row;b.onmouseleave=()=>ui.reviewHover=null});
 pn.querySelectorAll('[data-d]').forEach(b=>b.onclick=()=>{const t=b.dataset.x,d=b.dataset.d,c=DEC[t];armed=false;if(c&&c.d===d)delete DEC[t];else{DEC[t]={d,reason:null};sfx(d==='a'?'ok':'no')}renderUI(true)});
 pn.querySelectorAll('[data-r]').forEach(b=>b.onclick=()=>{DEC[b.dataset.x].reason=b.dataset.r;armed=false;renderUI(true)});
 pn.querySelectorAll('[data-note]').forEach(i=>i.oninput=()=>{NOTES[i.dataset.note]=i.value});
 pn.querySelectorAll('[data-fx]').forEach(b=>b.onclick=()=>{if(b.dataset.fx==='small'){const L=F.ap.filter(x=>x.side!=='sell').sort((a,c)=>a.v-c.v)[0];if(L)DEC[L.ticker]={d:'r',reason:'Size'}}else sells.forEach(x=>{if(DEC[x.ticker]&&DEC[x.ticker].d==='r')DEC[x.ticker]={d:'a'}});armed=false;renderUI(true)});
 pn.querySelectorAll('[data-chart]').forEach(b=>b.onclick=()=>openPick(PICK.find(x=>x.ticker===b.dataset.chart)));
 pn.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>go(b.dataset.go))}
function reviewResult(){const ap=PICK.filter(x=>DEC[x.ticker]&&DEC[x.ticker].d==='a'),rej=PICK.filter(x=>DEC[x.ticker]&&DEC[x.ticker].d==='r');const k=ui.res||'filled';const half=Math.ceil(ap.length/2);
 const fills=L=>`<table class="tb"><thead><tr><th>Trade</th><th class="r">Shares</th><th class="r">Price</th><th class="r">Value</th></tr></thead><tbody>${L.map(x=>`<tr><td>${x.side==='sell'?'Sell':'Buy'} ${x.ticker}</td><td class="r">${fmtN(x.shares)}</td><td class="r">$${x.price.toFixed(2)}</td><td class="r">${money(x.v)}</td></tr>`).join('')}</tbody></table>`;
 const none=L=>L.length?`<ul>${L.map(x=>`<li>${x.side==='sell'?'Sell':'Buy'} ${x.ticker}, price validation</li>`).join('')}</ul>`:'';
 const B={filled:[ap.length?`${ap.length} Filled`:'Nothing Approved',`<h3>The Executed Record Is The Portfolio’s Truth Now</h3>${ap.length?fills(ap):'<p class="empty">Every trade was rejected, so nothing would be recorded.</p>'}${rej.length?`<p class="lead">${rej.length} rejected: ${rej.map(x=>x.ticker).join(', ')}.</p>`:''}<p class="lead">Slot: consumed, disposition Filled.</p>`],
  partial:['Partially Filled',`<h3>Filled</h3>${fills(ap.slice(0,half))}<h3>Not Filled</h3>${none(ap.slice(half))}<p class="lead">Cross-source quote confirmation failed for the rest.</p><p class="lead">Slot: consumed, disposition Partially Filled.</p>`],
  retry:['Retryable',`<p class="warn"><b>Cross-source quote confirmation failed.</b>No simulated fills were recorded; the ledger is untouched.</p>${none(ap)}<p class="lead"><b>Slot: retained, state Retryable.</b> Operator decisions survived. You can retry the same proposals.</p>`],
  slot:['Slot Claimed Elsewhere',`<p class="warn"><b>This batch was claimed by another surface.</b>Slot claims are atomic, so exactly one execution can happen. Nothing was recorded from this screen.</p>`],
  fail:['Execute Failed',`<p class="warn"><b>Execute failed, nothing was recorded.</b>The ledger is untouched and your decisions are still saved.</p>`],drop:['0 Of '+ap.length+' Executed',`<p class="warn"><b>Every order reached a terminal drop.</b>No simulated fills were recorded.</p>${none(ap)}<p class="lead">Slot: consumed, disposition Execution Dropped.</p>`],block:['Execution Blocked',`<p class="warn"><b>Execution blocked by the server.</b>Execution window is unavailable. Your decisions are still saved.</p>`]}[k];
 const acts={filled:'<button class="btn pri" data-go="today">Back To Today</button><button class="btn" data-rnew>New Analyze</button>',partial:'<button class="btn" data-rv="filled">View Completed Fills</button><button class="btn pri" data-rv="filled">Retry Retained Proposals</button>',retry:'<button class="btn pri" data-rv="filled">Retry Retained Proposals</button><button class="btn" data-go="today">Back To Today</button>',slot:'<button class="btn pri" data-go="today">Back To Today</button>',drop:'<button class="btn pri" data-rnew>New Analyze</button><button class="btn" data-go="today">Back To Today</button>',block:'<button class="btn pri" data-rb>Back To Review</button>',fail:'<button class="btn pri" data-rb>Back To Review</button><button class="btn" data-go="today">Back To Today</button>'}[k];
 return`<div class="pscroll"><h2>${B[0]}</h2><div class="sub">${esc(RUN.d.name)}, ${esc(RUN.dateL)}. Preview only, nothing was sent.</div>${B[1]}<h3>See The Other Outcomes</h3><div class="seg">${[['filled','Filled'],['partial','Partially Filled'],['drop','All Dropped'],['retry','Retryable'],['slot','Slot Claimed'],['block','Blocked'],['fail','Failed']].map(([a,l])=>`<button data-ro2="${a}" aria-current="${k===a}">${l}</button>`).join('')}</div></div><div class="pfoot"><div class="row3">${acts}</div></div>`}
function wireResult(pn){pn.querySelectorAll('[data-ro2],[data-rv]').forEach(b=>b.onclick=()=>{ui.res=b.dataset.ro2||b.dataset.rv;renderUI(true)});const nb=pn.querySelector('[data-rnew]');if(nb)nb.onclick=()=>{const d=RUN.d,m=RUN.mode||'full',lg=RUN.legacy;sent=false;ui.res=null;ui.review=false;startRun(d,m,lg?'oct24':undefined)};const rb=pn.querySelector('[data-rb]');if(rb)rb.onclick=()=>{sent=false;ui.res=null;renderUI(true)};pn.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>go(b.dataset.go))}
// say and funnel
let sayK='';function say(txt_,who){const k=(who||'')+txt_;if(k===sayK)return;sayK=k;const e=$('#say');e.classList.remove('on');setTimeout(()=>{if(sayK!==k)return;e.innerHTML=txt_?(who?`<span class="who">${who}</span>`:'')+paint(txt_):'';if(txt_)e.classList.add('on')},sayK&&e.innerHTML?260:0)}
function setFun(vals,stage){const f=$('#fun');const F=RUN.fun;const h=F.map((q,i)=>`<div class="${stage<i?'dim':''}"><b>${vals&&vals[i]!=null?vals[i]:q[0]}</b><span>${q[1]}</span></div>`).join('');if(f._h!==h){f.innerHTML=h;f._h=h}}
let stepNow=-9;function setStep(i){if(i!==stepNow){stepNow=i;if(i>=0)sfx('step')}[...$('#steps').children].forEach((e,j)=>{e.className=j<i?'done':j===i?'now':''})}

// ---------- Hit targets
const hitsEl=$('#hits');const hitPool=[];
function hit(i,key,x,y,r,label,onClick,h){let b=hitPool[i];if(!b){b=document.createElement('button');b.type='button';hitsEl.appendChild(b);hitPool[i]=b;b.onmouseenter=()=>setHover(b._k);b.onmouseleave=()=>{if(ui.hover===b._k)setHover(null)};b.onfocus=()=>setHover(b._k);b.onblur=()=>{if(ui.hover===b._k)setHover(null)};b.onclick=()=>b._c&&b._c()}b._k=key;b._c=onClick;if(b._l!==label){b.setAttribute('aria-label',label);b._l=label}b.style.display='block';const s=Math.max(r*2,44),hh=h||s;b.style.width=s+'px';b.style.height=hh+'px';b.style.borderRadius=h?'22px':'50%';b.style.transform=`translate(${x-s/2}px,${y-(h?r:s/2)}px)`}
function hitsDone(n){for(let i=n;i<hitPool.length;i++)hitPool[i].style.display='none'}

// ---------- Director
function direct(dt){
 const v=ui.view;let tr=ui.tr;const q=ui.quick;
 const arms=pm.arms;arms.forEach(a=>{a.tgt=null;a.rg=0});
 const reach=(i,p,gap=.02,r=1)=>{arms[i].tgt=p;arms[i].gap=gap;arms[i].rg=r};
 let sx=wide()&&v!=='fleet'?340/W:0;let mktG=0,dustG=.2,rG=v==='fleet'?1.22:1.08,goal=[0,.1,0],zG=null;
 // ring
 if(v==='fleet'&&!tr)ringA+=ringV*dt;ringV*=Math.exp(-dt*2.4);
 const fz=ease(S.z);
 DESKS.forEach((d,ki)=>{const tgA=(90+ki*360/DESKS.length)*Math.PI/180;d.ang=damp(d.ang,tgA,2.2,dt);const a=d.ang+ringA;const base=narrow()?[[-1.95,4.55],[1.95,4.55],[-1.95,1.75],[1.95,1.75],[-1.95,-1.05],[1.95,-1.05],[0,-2.75],[0,-5]][Math.min(ki,7)].concat(0):(()=>{const hy=cam.E[2]*Math.tan(FOV/2),hx=hy*W/H;return[Math.cos(a)*clamp(hx-1.5,3.6,9),-Math.sin(a)*clamp(hy-1.42,2.1,3.5)+.42,Math.sin(a)*.5]})();const ps=1-.4*S.pz;d.base=[base[0]*ps,(base[1]+Math.sin(tNow*.5+d.ang*3)*.035)*ps,base[2]*ps]});
 if(v==='fleet'){const hd=ui.hover&&ui.hover.startsWith('d:')?deskById(ui.hover.slice(2)):null;
  if(hd&&!tr&&S.intro>.9)reach(0,hd.w,hd.rw*.98,1);
  if(tr&&tr.k==='enter'){const d=tr.d,t=tr.t;reach(0,d.w,d.rw*.98,1);if(t>.32){goal=d.w;rG=d.r*.56;arms[0].rg=1-sstep(.75,1,t)}if(t>1.05){S.z=clamp((t-1.05)/.95);goal=d.w;rG=lerp(d.r*.56,.92,ease(S.z))}if(t>=2.05){S.z=1;ui.view='desk';ui.tr=null;tr=null;ripple();renderUI(true);if(ui.pendTo===d.id){ui.pendTo=null;resumeReview(d)}if(ui.afterEnter){const ae=ui.afterEnter;ui.afterEnter=null;go(ae)}}}
  if(tr&&tr.k==='exit'){const d=tr.d,t=tr.t;S.z=1-clamp(t/.85);goal=d.w;rG=lerp(.92,d.r*.56,ease(1-S.z));if(t>.8){goal=[0,.1,0];rG=1.22}if(t>=1.5){S.z=0;ui.tr=null;tr=null;ui.desk=null;const fa=ui.fleetAfter;ui.fleetAfter=false;renderUI(true);if(fa)setTimeout(()=>go('jump:desks'),60)}}
 }
 if(narrow()&&ui.desk&&!ui.desk._ln){ui.desk._ln=1;phoneLay(ui.desk.hs);phoneLay(ui.desk.wl)}
 if(v==='desk'){const d=ui.desk;if(tr&&tr.k==='exit'){ui.view='fleet';renderUI(true);return direct(dt)}
  if(!tr)S.z=damp(S.z,1,3.2,dt);goal=[0,.08,0];rG=.92;const hk=ui.hover&&ui.hover.startsWith('h:')?ui.hover.slice(2):null;const h=hk&&listOf(d).find(x=>x.p.t===hk);if(h)reach(0,h.w,h.vs*.9,1)}
 if(v==='stock'){sx=wide()?-.56:0;rG=narrow()?.34:.82;goal=narrow()?[3.05,6.35,0]:[0,.05,0];if(narrow()){}else if(ui.stock.h)reach(0,ui.stock.h.w,ui.stock.h.vs*.9,1);else{const i=IDX[ui.stock.t];reach(0,[mPos[i*3],mPos[i*3+1],mPos[i*3+2]],mS[i]*.9,1)}}
 if(q){q.t+=dt;{const je=$('#job');if(je){const ln=jobLine();if(je._t!==ln){je.textContent=ln;je._t=ln}}}if(q.k==='update'&&v==='desk'){const hs=ui.desk.hs,i=Math.min(hs.length-1,Math.floor(q.t/(2.6/hs.length)));if(i!==q.i){q.i=i;hs[i].flash=1}reach(0,hs[i].w,hs[i].vs*.9,1)}
  if(q.k==='updateall'&&v==='fleet'){const ds=DESKS.filter(d=>!d.paused),i=Math.min(ds.length-1,Math.floor(q.t/(2.4/ds.length)));if(i!==q.i){q.i=i;ds[i].flash=1}reach(0,ds[i].w,ds[i].r*.98,1)}
  if(q.k==='scan'){if(q.t<2.8)S.scanR=q.t*9;else S.scanR=-1;if(q.t%1.3<dt)ripple([Math.sin(q.t),.2,1]);}
  if(q.t>3.1){const k_=q.k;ui.quick=null;S.scanR=-1;quickDone(k_)}}
 if(v==='run'){sx=0;const sc=sceneAt(),rel=run.t-sc.t0;mktG=1;dustG=0;
  S.z=damp(S.z,0,2.6,dt);goal=[0,.05,0];rG=.95;
  S.scanR=-1;
  const R=RUN,si=R.si,chosen=(n)=>[null,null,null,String(n)];$('#steps').classList.toggle('left',sc.k==='pick');$('#fun').classList.toggle('pk',sc.k==='pick');
  if(sc.k==='out'){say(R.intro);setFun([R.legacy?'0':null],-1);setStep(-1);mktG=sstep(.5,3,rel)}
  if(sc.k==='score'){const wt=rel/5.2;S.scanR=rel<5.2?wt*11:-1;if(rel<.1)ripple();if(Math.abs(rel-1.7)<dt||Math.abs(rel-3.4)<dt)ripple([.3,.2,1]);let cnt=0;if(rel<5.2){const rr=S.scanR;for(let i=0;i<N;i++){const dx=mPos[i*3]-pm.c[0],dy=mPos[i*3+1]-pm.c[1],dz=mPos[i*3+2]-pm.c[2];if(dx*dx+dy*dy+dz*dz<rr*rr)cnt++}}else cnt=N;const live=fmtN(Math.round(cnt/N*R.scoreN));if(R.legacy)setFun([live,rel>6?null:'',''],rel>6?1:0);else setFun([null,live,''],1);setStep(si.score);say(rel<6?R.scoreSay[0]:R.scoreSay[1])}
  if(sc.k==='stops'){setStep(si.stops);if(R.legacy){setFun(null,1);say(R.stopsSay)}else{setFun([null,'',''],0);const L=R.flagged.filter(f=>R.flagSet.has(f.t)).slice(0,4);if(L.length){const k=Math.min(L.length-1,Math.floor(Math.max(0,rel-.6)/3));const f=L[k];const i=IDX[f.t];say(`${f.t} flagged. ${f.why}`);reach(0,[mPos[i*3],mPos[i*3+1],mPos[i*3+2]],mS[i]*.85,1);if(k!==sc._k){sc._k=k;mG[i]=1;ripple([.5,.1,.8])}}else say(R.stopsSay)}}
  if(sc.k==='read'){setFun(null,2);setStep(si.read);let at=0,ln=sc.lines[0];for(const l of sc.lines){const d=readT(l);if(rel>=at&&rel<at+d)ln=l;at+=d}say(ln,'The PM, In Its Own Words');if(R.visit.length){const step=sc.dur/R.visit.length,vi=Math.min(R.visit.length-1,Math.floor(rel/step));sc.vis=R.visit[vi];sc.vt=rel-vi*step;const i=IDX[sc.vis];if(vi!==sc._v){sc._v=vi;mG[i]=1}reach(0,[mPos[i*3],mPos[i*3+1],mPos[i*3+2]],mS[i]*.8,sc.vt<step-.45?1:.3)}}
  if(sc.k==='pick'){setFun(chosen(sc.j+1),3);setStep(si.pick);$('#steps').classList.add('left');say('');sx=wide()?-.56:0;rG=.82;const i=IDX[sc.x.ticker];if(rel<.05){ripple([.6,.1,.7]);sfx(sc.x.side==='sell'?'sell':'pick')}reach(0,[mPos[i*3],mPos[i*3+1],mPos[i*3+2]],mS[i]*.85,rel<sc.dur-.75?1:0);if(Math.abs(rel-(sc.dur-.75))<dt)ripple([.5,0,.8])}
  if(sc.k==='val'){setFun(chosen(PICK.length),3);setStep(si.val);$('#steps').classList.remove('left');rG=.95;{const rj=R.rej.find(q=>IDX[q.t]!=null&&role[IDX[q.t]]===4);if(rj){const i=IDX[rj.t];reach(0,[mPos[i*3],mPos[i*3+1],mPos[i*3+2]],mS[i]*.85,1)}}say(R.rej.length?`The validator stopped ${R.rej.map(q=>q.t).join(', ')}. ${(R.rej[0].rej||'').replace(/^./,c=>c.toUpperCase())}`:`The validator passed ${PICK.length===1?'it':`all ${PICK.length}`}.`)}
  if(sc.k==='risk'){setFun(chosen(PICK.length),3);setStep(si.pick+(R.legacy?0:1));$('#steps').classList.remove('left');rG=.95;say(sc.lines[0],'The PM, In Its Own Words');if(R.legacy)['FRO','HAFN','ASC'].forEach((t,k)=>{const i=IDX[t];reach(k,[mPos[i*3],mPos[i*3+1],mPos[i*3+2]],mS[i]*.8,sstep(.2+k*.35,.8+k*.35,rel))})}
  if(sc.k==='fail'){setFun(null,2);say('Analysis stopped. The PM did not produce a valid plan. This is a preview of how a failed run ends, and what was retained stays on screen.');rG=.95;mktG=1}
  if(sc.k==='ready'){setStep(si.ready);setFun(chosen(PICK.length),3);say(`${PICK.length===1?'One trade':`${fmtN(PICK.length)} trades`} ready for your review. Nothing has been sent.`);mktG=1-sstep(.2,2.6,rel);rG=.92;if(rel>3.8&&run.t>=sc.t1-.25){toReview()}}
  if(run)run._mkt=mktG}
 if(v==='review'){sx=wide()?-.22:0;rG=.92;goal=[0,.05,0];const t=ui.reviewHover||(ui.hover&&ui.hover.startsWith('p:')?ui.hover.slice(2):null);if(t){const i=IDX[t];reach(0,[mPos[i*3],mPos[i*3+1],mPos[i*3+2]],mS[i]*.85,1)}}
 S.pz=damp(S.pz,0,4.5,dt);if(ui.draining&&v==='desk'){ui.draining.t+=dt;const d=ui.desk,live=d.hs.filter(x=>x.gone&&x.goneAt&&x.goneAt<=tNow&&(x.vis||0)>.08);if(live[0])reach(0,live[0].w,live[0].vs*.8,1);if(!d.hs.some(x=>(x.vis||0)>.03)){ui.draining=null;d.hs=[]}}
 {const on=(v==='desk'||v==='fleet')&&!ui.tr;const sc=on?(S.sc||0):0;S.sy=sc/H*2;const dp=ease(clamp(sc/(H*.62)));S.deep=dp;S.sb=S.sy;if(dp>.001){const nx=(S.dockX||60)/W*2-1,ny=1-(S.dockY||100)/H*2,hz=cam.E[2]*Math.tan(FOV/2);const sb=S.sy*(1-dp);S.sb=sb;const dock=[(nx-cam.sx)*hz*(W/H),(ny-sb)*hz,0];if(VW){const Vb=mulM(persp(FOV,W/H,.1,300,cam.sx,sb),VW);const px_=Vb[0]*dock[0]+Vb[4]*dock[1]+Vb[8]*dock[2]+Vb[12],py_=Vb[1]*dock[0]+Vb[5]*dock[1]+Vb[9]*dock[2]+Vb[13],pw_=Vb[3]*dock[0]+Vb[7]*dock[1]+Vb[11]*dock[2]+Vb[15];if(pw_>.01){const sx_=(px_/pw_*.5+.5)*W,sy_=(.5-py_/pw_*.5)*H,ps=H/(2*Math.tan(FOV/2)*pw_);dock[0]+=((S.dockX||60)-sx_)/ps;dock[1]+=(sy_-(S.dockY||100))/ps}}goal=V.mix(goal,dock,dp);rG=lerp(rG,.2,dp);arms.forEach(a=>{a.tgt=null;a.rg=0})}}
 pm.goal=narrow()&&v!=='run'?[goal[0],goal[1]+.75,goal[2]]:goal;pm.Rg=narrow()?rG*.82:rG;S.sxG=sx;S.mktG=mktG;S.dustG=dustG;
}
const fmtN=n=>Number(n).toLocaleString('en-US');

// ---------- Update
function update(dt){
 S.intro=clamp(S.intro+dt/1.6);
 if(ui.tr)ui.tr.t+=dt;
 direct(dt);
 cmx=damp(cmx,mx,2,dt);cmy=damp(cmy,my,2,dt);
 cam.E=[cmx*.28,.32+cmy*.14,camZ()];cam.C=[0,0,0];cam.sx=damp(cam.sx,S.sxG,3.2,dt);
 F_=V.norm(V.sub(cam.C,cam.E));R_=V.norm(V.cross(F_,[0,1,0]));U_=V.cross(R_,F_);
 VW=lookM(cam.E,cam.C);cam.sy=S.sy||0;PR=persp(FOV,W/H,.1,300,cam.sx,cam.sy);VP=mulM(PR,VW);
 {const tg=ui.desk&&(ui.view!=='fleet'||(ui.tr&&ui.tr.k==='enter'))?ui.desk.col:[0,0,0];const kk=Math.max(S.z,ui.view==='run'||ui.review?1:0);S.tint=S.tint||[0,0,0];dampV(S.tint,V.s(tg,kk),2.2,dt)}S.mkt=damp(S.mkt,S.mktG,1.5,dt);S.dust=damp(S.dust,S.dustG,1.2,dt);
 // PM
 const before=[...pm.c];const speedK=ui.tr?5.2:((S.deep||0)>.01?11:3.2);dampV(pm.c,pm.goal,speedK,dt);
 const vl=V.s(V.sub(pm.c,before),1/Math.max(dt,.001)),sp=V.len(vl);
 if(sp>.05)pm.vel=V.norm(V.mix(pm.vel,V.norm(vl),.25));
 pm.str=damp(pm.str,1+Math.min(sp*.075,.6),6,dt);
 const introR=easeOut(S.intro)*(1+.06*Math.sin(S.intro*9)*(1-S.intro));
 pm.R=damp(pm.R,pm.Rg*(S.intro<1?introR:1),3.6,dt);
 pm.rip.forEach(r=>r.t+=dt);
 pm.arms.forEach((a,i)=>{if(a.tgt){if(a.on<.01)a.p=[...a.tgt];const first=a.on<.01;dampV(a.p,a.tgt,first?60:9,dt);a.on=1}a.reach=damp(a.reach,a.rg,a.rg>a.reach?5.6:7,dt);if(a.reach<.01&&!a.tgt)a.on=0});
 // Desks
 const fz=ease(S.z);
 const inRun=ui.view==='run',review=ui.view==='review'||(ui.view==='stock'&&ui.prev==='review');
 const zD=ui.desk;
 let runOrbGoal=null;
 if(inRun){const sc=sceneAt();runOrbGoal=sc.k==='ready'?1:0}
 DESKS.forEach(d=>{const isD=d===zD;let g=d.base,a=sstep(.05+d.ang*.04,.6+d.ang*.04,S.intro);let rr=d.r;
  if(inRun||review){a=0}
  if(ui.view==='desk'||ui.view==='stock'||ui.tr){if(isD){g=V.mix(d.base,[0,.08,0],fz);rr=lerp(d.r,17,Math.pow(fz,2.4));a*=1-sstep(.5,.92,fz)}else{g=V.mix(d.base,V.s(d.base,2.4),fz);a*=1-sstep(0,.55,fz)}}
  if(inRun&&isD){const sc=sceneAt(),rel=run.t-sc.t0;const mid=[wide()?6.6:0,wide()?2.35:3.2,-2];if(sc.k==='ready'){g=V.mix(mid,[0,.08,0],ease(sstep(1.2,3.6,rel)));rr=lerp(.62,17,Math.pow(ease(sstep(1.9,3.9,rel)),2.4));a=1-sstep(2.9,3.8,rel)}else{g=mid;rr=.62;a=sc.k==='pick'?0:sstep(.4,2,run.t)}}
  dampV(d.w,g,ui.tr||inRun?30:12,dt);rr*=isD&&fz>.05?1:(1-.3*S.pz);d.rw=d.rw==null?rr:damp(d.rw,rr,30,dt);d.alpha=damp(d.alpha,a,inRun?4:9,dt);
  const hv=ui.hover==='d:'+d.id?1:0;d.hov=damp(d.hov,hv,9,dt);d.flash=d.flash?Math.max(0,d.flash-dt*1.7):0;
  // holdings
  const hA=(inRun||review)?0:1;
  [[d.hs,'book'],[d.wl,'watch']].forEach(([lst,tb])=>lst.forEach((h,i)=>{const inDesk=isD&&!inRun&&!review;const vT=h.gone?(h.goneAt&&h.goneAt>tNow?1:0):tb==='book'?(inDesk&&fz>.5&&ui.tab!=='book'?0:1):(inDesk&&fz>.9&&ui.tab==='watch'?1:0);h.vis=damp(h.vis==null?(tb==='book'?1:0):h.vis,vT,6,dt);if(tb==='watch'&&h.vis<.01&&vT===0){h.dA=0;return}const orbR=(isD&&fz>.05)?d.r:Math.min(d.r,d.rw||d.r);const R=orbR*.74,yaw=tNow*.05;const f=h.f,c=Math.cos(yaw),s=Math.sin(yaw);const loc=[(f[0]*c-f[2]*s)*R,f[1]*R,(f[0]*s+f[2]*c)*R];const inO=V.add(d.w,loc);const sml=h.sz*orbR*.34;let pos,sz;
   const ly=narrow()?(h.layN||[h.lay[1]*.62,h.lay[0]*.86+.9,h.lay[2]]):[h.lay[0]*(1-.4*S.pz),(h.lay[1]+Math.sin(tNow*.6+i*1.7)*.022)*(1-.4*S.pz),h.lay[2]];const veV=easeOut(h.vis);if(isD&&(fz>0)&&!inRun&&!review){pos=V.mix(inO,V.mix(pm.c,ly,veV),fz);sz=lerp(sml,h.sz*(1-.22*S.pz),fz)*(fz>.5?clamp(h.vis*1.3):1)}else{pos=inO;sz=sml*(tb==='book'?1:0)}
   h.a=d.alpha<.01&&!(isD&&fz>.02)?0:(isD&&fz>.02?Math.max(d.alpha,fz):d.alpha)*hA*(fz>.5?clamp(h.vis*3):1);if(tb==='watch'&&!isD)h.a=0;
   let al=h.a;const st=ui.view==='stock'?ui.stock:null;
   if(st&&st.h===h){pos=[1.62,.02,.7];sz=.54;al=narrow()?0:1}else if(st&&isD)al*=.0;
   if(!h.init){h.w=[...pos];h.init=1}dampV(h.w,pos,(ui.tr||fz<.99)?60:7,dt);h.vs=h.vs==null?sz:damp(h.vs,sz,8,dt);h.dA=damp(h.dA||0,al,8,dt);
   h.hov=damp(h.hov,ui.hover==='h:'+h.p.t&&isD?1:0,10,dt);h.flash=h.flash?Math.max(0,h.flash-dt*1.6):0}));
 });
 // Market
 const m=S.mkt;const sc=inRun?sceneAt():null,rel=inRun?run.t-sc.t0:0;
 const scan=S.scanR>0?S.scanR:-1;
 for(let i=0;i<N;i++){const r=role[i];let tx=lerp(FAR[i*3],NEAR[i*3],m),ty=lerp(FAR[i*3+1],NEAR[i*3+1],m),tz=lerp(FAR[i*3+2],NEAR[i*3+2],m);let aT,sT=lerp(.05,.024+hash(i)*.012,m),kS=2.2;
  aT=lerp(S.dust,1,m);
  if(inRun){const k=sc.k;
   if(k==='score'&&rel>6.2){const dl=hash(i)*1.6;aT=rel-6.2>dl?(r>=1?.95:.1):1;if(r>=1)sT=.034}
   if(k==='stops'){aT=r>=1?.9:.08;if(r>=1)sT=.034;if(RUN.flagSet.has(D.T[i])){aT=1;sT=.15;kS=3}}
   if(k==='read'||k==='pick'||k==='val'||k==='risk'||k==='ready'){aT=r===1?(k==='read'?.2:.1):r===0?.035:1;if(r===1)sT=.03;
    if(r>=2){const tk=D.T[i];const tp=topRing[tk];if(tp){tx=tp[0];ty=tp[1];tz=tp[2];sT=.085;kS=2.6;aT=k==='read'?1:.22}}}
   if(k==='ready')aT*=1-sstep(.2,2.2,rel)}
  if(r===4&&inRun&&sc.k==='val'){sT=.17;aT=1;kS=3}if(r===3&&inRun){const j=PICK.findIndex(x=>x.ticker===D.T[i]);const kk=sc.k;let hold=false;
   if(kk==='pick'){if(sc.j>j)hold=true;else if(sc.j===j){if(rel>.75&&rel<sc.dur-.7){tx=1.62;ty=.02;tz=.7;sT=.54;aT=1;kS=4}else if(rel>=sc.dur-.7){hold=true}else{aT=1;sT=.11}}}
   else if(kk==='val'||kk==='risk'||kk==='ready')hold=true;
   if(hold){const s=holdSlot(j,kk==='pick'?1.62:2.15);tx=s[0];ty=s[1];tz=s[2];sT=.17;aT=1;kS=3.4}
   if(kk==='ready'&&hold){const s=holdSlot(j,2.15),g=reviewSlot(j),u=ease(sstep(1.6,3.8,rel));tx=lerp(s[0],g[0],u);ty=lerp(s[1],g[1],u);tz=lerp(s[2],g[2],u);sT=lerp(.17,.34,u);aT=1}}
  if(r===4&&(ui.view==='review'||(ui.view==='stock'&&ui.prev==='review'))){const j=RUN.rej.findIndex(v=>v.t===D.T[i]);tx=-5.2+j*1.3;ty=-3.05;tz=0;sT=.26;aT=ui.view==='stock'?0:.55;kS=4}else if(r===3&&(ui.view==='review'||(ui.view==='stock'&&ui.prev==='review'))){const j=PICK.findIndex(x=>x.ticker===D.T[i]);const g=reviewSlot(j);const st=ui.view==='stock'?ui.stock:null;const hk=ui.reviewHover===D.T[i];tx=g[0];ty=g[1];tz=g[2];sT=.34+(hk?.04:0);aT=1;kS=4;if(st){if(st.t===D.T[i]){tx=1.62;ty=.02;tz=.7;sT=.54}else aT=0}}
  else if(ui.view==='review'&&r!==3)aT=0;
  if(!(inRun)&&ui.view!=='review'&&!(ui.view==='stock'&&ui.prev==='review')&&role[i]===0){}
  const u=1-Math.exp(-kS*dt);mPos[i*3]+=(tx-mPos[i*3])*u;mPos[i*3+1]+=(ty-mPos[i*3+1])*u;mPos[i*3+2]+=(tz-mPos[i*3+2])*u;
  mA[i]+=(aT-mA[i])*(1-Math.exp(-3*dt));mS[i]+=(sT-mS[i])*(1-Math.exp(-5*dt));mG[i]*=Math.exp(-2.4*dt);
  if(scan>0){const dx=mPos[i*3]-pm.c[0],dy=mPos[i*3+1]-pm.c[1],dz=mPos[i*3+2]-pm.c[2],d=Math.sqrt(dx*dx+dy*dy+dz*dz);const b=Math.exp(-Math.pow((d-scan)/.55,2));if(b>mG[i])mG[i]=b}}
 // Chart progress
 const chartOn=(ui.view==='stock'&&ui.stock.s)||(inRun&&sc.k==='pick'&&rel>.9&&rel<sc.dur-.45);S.chart=damp(S.chart,chartOn?1:0,chartOn?5:9,dt);
 if(toastT&&tNow>toastT){$('#toast').classList.remove('on');toastT=0}
}
// ---------- Draw
function drawGL(){
 nI=0;
 for(let i=0;i<N;i++){let c=role[i]>=2?MCOL[i]:STEEL,al=mA[i];if(role[i]===3&&ui.review){const dc=DEC[D.T[i]];if(dc&&dc.d==='r'){c=STEEL;al*=.5}}put([mPos[i*3],mPos[i*3+1],mPos[i*3+2]],mS[i],mG[i],0,c,al)}
 DESKS.forEach(d=>{d.hs.concat(d.wl).forEach(h=>{if((h.dA||0)<.004)return;const dk=Math.max(h.hov,h.flash||0);put(h.w,h.vs,dk*.35,0,h.col,h.dA)});if(d.alpha>.003){const ov_=(d.paused?.6:1);put(d.w,d.rw,Math.max(d.hov,d.flash||0),1,d.col,d.alpha*ov_,d.rw)}});
 for(let i=0;i<nI;i++)ORD[i]=i;const sub=ORD.slice(0,nI).sort((a,b)=>KEYS[b]-KEYS[a]);
 for(let j=0;j<nI;j++){const i=sub[j]*STR;for(let k=0;k<STR;k++)SORT[j*STR+k]=INST[i+k]}
 const bz=V.dot(V.sub(pm.c,cam.E),F_);let split=0;while(split<nI&&KEYS[sub[split]]>bz)split++;
 gl.viewport(0,0,canvas.width,canvas.height);gl.disable(gl.DEPTH_TEST);gl.disable(gl.BLEND);
 gl.useProgram(pBG.p);gl.uniform1f(pBG.u.t,tNow);gl.uniform1f(pBG.u.a,W/H);gl.uniform1f(pBG.u.sx,cam.sx);gl.uniform3fv(pBG.u.tint,S.tint);fsq();
 gl.enable(gl.BLEND);gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
 gl.useProgram(pB.p);const u=pB.u;gl.uniform1f(u.t,tNow);gl.uniformMatrix4fv(u.VW,false,VW);gl.uniformMatrix4fv(u.PR,false,PR);gl.uniform1f(u.focus,V.dot(V.sub(pm.c,cam.E),F_));gl.uniform1f(u.aper,.06);gl.uniform3fv(u.E,cam.E);gl.uniform3fv(u.R,R_);gl.uniform3fv(u.U,U_);gl.uniform3fv(u.F,F_);gl.uniform4f(u.PMS,pm.c[0],pm.c[1],pm.c[2],pm.R);
 gl.bindVertexArray(vao);gl.bindBuffer(gl.ARRAY_BUFFER,ibuf);gl.bufferSubData(gl.ARRAY_BUFFER,0,SORT.subarray(0,nI*STR));vao.setP(0);if(split>0)gl.drawArraysInstanced(gl.TRIANGLE_STRIP,0,4,split);
 // PM
 const b=pBlob.u;gl.useProgram(pBlob.p);gl.uniform3fv(b.E,cam.E);gl.uniform3fv(b.R,R_);gl.uniform3fv(b.U,U_);gl.uniform3fv(b.F,F_);gl.uniform3fv(b.uC,pm.c);gl.uniform3fv(b.uVel,pm.vel);gl.uniform1f(b.tanF,Math.tan(FOV/2));gl.uniform1f(b.asp,W/H);gl.uniform1f(b.sx,cam.sx);gl.uniform1f(b.sy,S.sb==null?(cam.sy||0):S.sb);gl.uniform1f(b.t,tNow);gl.uniform1f(b.uRad,pm.R);gl.uniform1f(b.uStr,pm.str);gl.uniform1f(b.pxs,2*Math.tan(FOV/2)/canvas.height);
 let bound=pm.R*1.9*pm.str;const A=new Float32Array(36);const on=[0,0,0];
 pm.arms.forEach((a,k)=>{if(a.on&&a.reach>.012){on[k]=1;const c=pm.c,dv=V.sub(a.p,c),dist=Math.max(V.len(dv),.01),dir=V.s(dv,1/dist);const base=V.add(c,V.s(dir,pm.R*.8));const tip=V.sub(a.p,V.s(dir,a.gap));const perp=V.norm(V.cross(dir,[.1,.2,1]));const mid=V.mix(base,tip,.5);const ctrl=V.add(mid,V.s(perp,dist*.09*a.bend+Math.sin(tNow*.9+k*2)*.012*dist+.012));
   const u=clamp(a.reach);const Q1=V.mix(base,ctrl,u),Q2=V.add(V.add(V.s(base,(1-u)*(1-u)),V.s(ctrl,2*u*(1-u))),V.s(tip,u*u));const rB=pm.R*.16*sstep(0,.2,u)+.02,rM=.026+.014*sstep(.0,.3,u),rT=lerp(.055,Math.min(.15,Math.max(.085,a.gap*.2)),sstep(.8,1,u));
   A.set([base[0],base[1],base[2],rB,Q1[0],Q1[1],Q1[2],rM,Q2[0],Q2[1],Q2[2],rT],k*12);bound=Math.max(bound,V.len(V.sub(Q2,c))+.6)}});
 gl.uniform1f(b.uBound,bound);gl.uniform1f(b.uK,.16);gl.uniform4fv(b.uA,A);gl.uniform3f(b.uOn,on[0],on[1],on[2]);
 gl.uniform4f(b.uRip,0,0,0,0);gl.uniform4fv(b.uRip,new Float32Array([...pm.rip[0].d,pm.rip[0].t,...pm.rip[1].d,pm.rip[1].t]));
 const SP=[],SC=[];DESKS.forEach(d=>{if(d.alpha>.05&&SP.length<32&&d.rw<6&&SC.length<24){SP.push(d.w[0],d.w[1],d.w[2],d.rw);SC.push(...d.col)}});while(SP.length<32){SP.push(0,0,-99,0);SC.push(0,0,0)}gl.uniform4fv(b.uS,new Float32Array(SP));gl.uniform3fv(b.uSC,new Float32Array(SC));gl.uniform1i(b.uSN,Math.min(8,DESKS.filter(d=>d.alpha>.05&&d.rw<6).length));
 fsq();
 gl.useProgram(pB.p);gl.bindVertexArray(vao);if(split<nI){gl.bindBuffer(gl.ARRAY_BUFFER,ibuf);vao.setP(split*44);gl.drawArraysInstanced(gl.TRIANGLE_STRIP,0,4,nI-split)}
 gl.bindVertexArray(null);gl.disable(gl.BLEND);
}
function lab(s,x,y,o={}){ctx.save();ctx.font=o.mono?`500 ${(o.s||15)-1}px "Monaspace Neon"`:`${o.w||550} ${o.s||15}px Geist`;ctx.textAlign=o.a||'center';ctx.textBaseline=o.b||'alphabetic';ctx.globalAlpha=o.al==null?1:o.al;ctx.shadowColor='rgba(0,0,0,.85)';ctx.shadowBlur=o.sh==null?10:o.sh;ctx.fillStyle=o.c||'#f1f3f6';ctx.fillText(s,x,y);ctx.restore()}
function drawOverlay(){ctx.clearRect(0,0,W,H);let hi=0;const v=ui.view;const fz=ease(S.z);
 // Desk labels

 DESKS.forEach(d=>{if(d.alpha<.04||d.rw>4)return;const p=proj(d.w);if(!p)return;const r=d.rw*p.s;const al=d.alpha*(1-sstep(0,.3,fz));
  const y=p.y+r+24;const hov=d.hov;const inRunOrb=v==='run';
  const nmW=d.name.split(' ');const nmK=nmW.length>2?2:1;const nm=d.name.length>(narrow()?13:20)&&nmW.length>1?[nmW.slice(0,nmK).join(' '),nmW.slice(nmK).join(' ')]:[d.name];nm.forEach((t,i)=>lab(t,p.x,y+i*20,{s:17,w:620,al:al*(d.paused?.8:1),c:d.txt}));const yo=y+(nm.length-1)*20;
  if(S.pz>.4&&!inRunOrb){}else if(inRunOrb){lab(money(RUN?RUN.cash:d.cash),p.x,y+21,{s:15,w:500,al,c:'#b4bac4'})}else{lab(money(d.equity),p.x,yo+21,{s:15.5,w:520,al:al*(d.paused?.7:1),c:'#dfe3e9'});if(!narrow()){lab((d.deskStatus||d.status)==='incubating'?'Incubating':d.paused?'Paused':signMoney(d.day)+' Today',p.x,yo+41,{s:14.5,w:500,al:al*(.86+.14*hov),c:d.paused?'#868d98':d.day>=0?'#7fe3b4':'#ff9a92'});const sg=deskSignal(d);if(sg)lab(sg,p.x,yo+60,{s:14,w:550,al,c:'#f2c078'})}}
  if(v==='fleet'&&!ui.tr&&al>.5)hit(hi++,'d:'+d.id,p.x,p.y,Math.max(r,S.pz>.4?30:70),`${d.name}, ${money(d.equity)}, ${signMoney(d.day)} today`,()=>{ui.pane=null;enterDesk(d)},S.pz>.4?r*2+30:Math.max(r,70)+r+(d.name.length>20?86:66))});
 // Holdings
 const d=ui.desk;if(d&&(v==='desk'||(v==='stock'&&ui.stock.h))&&!ui.review){listOf(d).forEach(h=>{if(h.dA<.03)return;const p=proj(h.w);if(!p)return;const r=h.vs*p.s;const al=h.dA*sstep(.75,1,fz);if(al<.02)return;const isHero=ui.stock&&ui.stock.h===h;if(isHero){if(!narrow())lab(h.p.t,p.x,p.y+r+28,{s:22,w:640,al,mono:1});return}const small=S.pz>.4;const near=!h.isW&&(h.p.px/h.p.stop-1)*100<3;const y=p.y+r+18;lab(h.p.t,p.x,y,{s:(small?14:16)+h.hov*1.5,al,mono:1});if(small){if(v==='desk'&&!ui.tr)hit(hi++,'h:'+h.p.t,p.x,p.y,Math.max(r+4,24),h.p.t,()=>{ui.pane=null;openStock(h)},Math.max(r+4,24)+r+24);return}if(h.isW){const held=d.pos.some(q=>q.t===h.p.t);lab(`Score ${(h.p.score??0).toFixed(1)}`,p.x,y+18,{s:14,w:520,al,c:'#dfe3e9'});if(held)lab('Held',p.x,y+36,{s:13.5,w:520,al,c:'#7fe3b4'});if(h.hov>.02)lab(h.p.sec||'',p.x,y+(held?54:36),{s:14,w:500,al:al*h.hov,c:h.p.sec?secCss(h.p.sec):'#b4bac4'});if(v==='desk'&&!ui.tr)hit(hi++,'h:'+h.p.t,p.x,p.y,Math.max(r+6,34),`${h.p.t}, score ${(h.p.score??0).toFixed(1)}`,()=>openStock(h),Math.max(r+6,34)+r+50);return}if(!narrow())lab(pct(h.p.pp),p.x,y+18,{s:14,w:520,al,c:h.p.pp>=0?'#7fe3b4':'#ff9a92'});if(near&&!narrow())lab(h.p.px<h.p.stop?((1-h.p.px/h.p.stop)*100).toFixed(1)+'% Below Stop':((h.p.px/h.p.stop-1)*100).toFixed(1)+'% To Stop',p.x,y+36,{s:13.5,w:520,al,c:'#f2c078'});
   if(h.hov>.02){lab(money(h.p.v),p.x,y+(near?54:36),{s:14,w:500,al:al*h.hov,c:'#dfe3e9'});lab(h.p.sec||'',p.x,y+(near?72:54),{s:14,w:500,al:al*h.hov,c:h.p.sec?secCss(h.p.sec):'#b4bac4'})}
   if(v==='desk'&&!ui.tr)hit(hi++,'h:'+h.p.t,p.x,p.y,Math.max(r+6,34),`${h.p.t}, ${money(h.p.v)}, ${pct(h.p.pp)}`,()=>openStock(h),Math.max(r+6,34)+r+50)})}
 if(v==='desk'&&ui.lens==='sector'&&ui.tab==='book'&&!ui.pane&&S.secLab)S.secLab.forEach(q=>{const pp=proj(q.p);if(pp)lab(`${q.k.replace('Communication Services','Communication').replace('Financial Services','Financials').replace('Consumer ','').replace('Basic Materials','Materials')} ${Math.round(q.pct)}%`,pp.x,pp.y,{s:15,w:600,c:q.k==='Other'?'#b4bac4':secCss(q.k)})});
 // Run labels
 if(v==='run'){const sc=sceneAt(),rel=run.t-sc.t0;
  const pickLab=(t,al,o={})=>{const i=IDX[t];if(i==null)return null;const p=proj([mPos[i*3],mPos[i*3+1],mPos[i*3+2]]);if(!p)return null;const r=mS[i]*p.s;lab(t,p.x,p.y+r+(o.dy||18),{s:o.s||15,w:620,al,mono:1,...o});return{p,r}};
  if(sc.k==='stops')RUN.flagged.forEach(f=>{if(RUN.flagSet.has(f.t))pickLab(f.t,sstep(0,.5,rel),{s:15.5})});if(sc.k==='read'&&sc.vis&&!RUN.legacy){const q=pickLab(sc.vis,1,{s:16.5});const sv=RUN.scoreOf[sc.vis];if(q&&sv!=null)lab(`Score ${sv.toFixed(1)}`,q.p.x,q.p.y+q.r+38,{s:14.5,w:560,c:'#dfe3e9',al:sstep(.05,.3,sc.vt)})}if(sc.k==='read'&&sc.vis&&RUN.legacy){const st=stocks[sc.vis];const q=pickLab(sc.vis,1,{s:16.5});if(q&&st&&st.fact){const f=st.fact;const pad=q.p.x>proj(pm.c).x?26:-214;const x=clamp(q.p.x+pad,24,W-214),y=clamp(q.p.y-48,150,x<650?H-420:H-270);const rows=[['Momentum',f.pm],['Earnings Growth',f.eg],['Quality',f.q],['Value Timing',f.vt],['Volume',f.vol],['Low Volatility',f.calm]];ctx.save();ctx.globalAlpha=sstep(.05,.3,sc.vt);ctx.fillStyle='rgba(12,13,16,.62)';ctx.beginPath();ctx.roundRect(x-12,y-26,212,146,12);ctx.fill();ctx.restore();const a=sstep(.05,.3,sc.vt);lab(`Score ${st.score.toFixed(1)}`,x,y,{a:'left',s:16,w:620,al:a,sh:0});rows.forEach((r,j)=>{const yy=y+21+j*18;lab(r[0],x,yy,{a:'left',s:13.5,w:450,al:a,c:'#b4bac4',sh:0});lab(r[1]==null?'':String(Math.round(r[1])),x+188,yy,{a:'right',s:13.5,w:600,al:a,sh:0})})}}
  if(sc.k==='read'){RUN.top.forEach((tk,i)=>{if(i%6===0&&tk!==sc.vis)pickLab(tk,.5*sstep(1,3,rel),{s:13.5,w:500,dy:14,c:'#b4bac4'})})}
  PICK.forEach((x,j)=>{let on=0,hero=false;if(sc.k==='pick'&&sc.j>j)on=1;if(sc.k==='pick'&&sc.j===j){on=sstep(.02,.25,rel);hero=rel>.9&&rel<sc.dur-.6}if(sc.k==='val'||sc.k==='risk'||sc.k==='ready')on=1;if(on>.02)pickLab(x.ticker,on,hero?{s:22,dy:28}:{s:15,dy:16})});
  if(sc.k==='risk'&&RUN.legacy){const a=sstep(1.3,1.9,rel);const p=proj([1.9,.14,0]);if(p&&a>0){lab('45% Of The Book',p.x,p.y,{a:'left',s:34,w:620,al:a});lab('$255,900, Or 4.6%, If All Three Stop Out',p.x,p.y+27,{a:'left',s:16,w:500,al:a,c:'#dfe3e9'})}}
 }
 if(ui.view==='review'||(ui.view==='stock'&&ui.prev==='review')){PICK.forEach((x,j)=>{const i=IDX[x.ticker];const p=proj([mPos[i*3],mPos[i*3+1],mPos[i*3+2]]);if(!p||mA[i]<.05)return;const r=mS[i]*p.s;const hero=ui.stock&&ui.stock.t===x.ticker;const dc=DEC[x.ticker];lab(x.ticker,p.x,p.y+r+(hero?28:19),{s:hero?22:16,al:mA[i],mono:1});if(!hero){const tag=dc?(dc.d==='a'?'Approved':dc.reason?'Rejected':'Needs Reason'):(x.side==='sell'?'Sell ':'')+money(x.v);lab(tag,p.x,p.y+r+38,{s:14,w:520,al:mA[i],c:dc?(dc.d==='a'?'#7fe3b4':dc.reason?'#ff9a92':'#f2c078'):'#dfe3e9'});if(ui.view==='review')hit(hi++,'p:'+x.ticker,p.x,p.y+4,Math.max(r+6,30),`${x.ticker}, ${money(x.v)}`,()=>{ui.open=x.ticker;renderUI(true)})}})}
 if(v==='run'&&sceneAt().k==='val')RUN.rej.forEach(q=>{const i=IDX[q.t];if(i==null||role[i]!==4)return;const p=proj([mPos[i*3],mPos[i*3+1],mPos[i*3+2]]);if(p)lab(q.t,p.x,p.y+mS[i]*p.s+18,{s:15.5,w:620,mono:1,c:'#f2c078'})});
 if(v==='review'&&RUN)RUN.rej.forEach(q=>{const i=IDX[q.t];if(i==null||role[i]!==4)return;const p=proj([mPos[i*3],mPos[i*3+1],mPos[i*3+2]]);if(!p)return;const r=mS[i]*p.s;lab(q.t,p.x,p.y+r+18,{s:15,mono:1,c:'#b4bac4'});lab('Stopped',p.x,p.y+r+36,{s:13.5,w:520,c:'#868d98'})});
 orbCard();
 // Chart
 let cs=null;const inS=ui.view==='stock';if(inS){const st=ui.stock;cs={s:rangeStock(st.s,st.rng),x:st.x,head:st.t,sub:st.pick?`${st.pick.side==='sell'?'Sell':'Buy'} ${fmtN(st.pick.shares)} At $${st.pick.price.toFixed(2)}`:`${st.h.p.sec||''}`,t0:st.at,reason:''}}
 else if(v==='run'){const sc=sceneAt();if(sc.k==='pick'){const x=sc.x;const sl=x.side==='sell';cs={s:x.s,x:sl?null:x,head:x.ticker,sub:`${sl?'Sell':'Buy'} ${fmtN(x.shares)} At $${x.price.toFixed(2)}`,t0:tNow-(run.t-sc.t0-.9),reason:x.reason};const f=$('#facts');const k='rf'+x.ticker;if(f._k!==k){f._k=k;f.hidden=false;f.innerHTML=sl?fact(money(x.v),'Proceeds, '+(x.share*100).toFixed(1)+'% Of Book')+fact('$'+x.price.toFixed(2),'Price')+(x.flag?`<div><b class="fsm">${esc(x.flag.split(':')[0].replace(/\w\S*/g,w=>w[0]+w.slice(1).toLowerCase()))}</b><span>Why It Was Flagged</span></div>`:''):fact(money(x.v),'Size, '+(x.share*100).toFixed(1)+'% Of Book')+fact('$'+x.stop.toFixed(2),'Stop')+fact('$'+x.target.toFixed(2),'Target')+fact(x.rr.toFixed(1)+' To 1','Reward To Risk')+fact(money(x.risk),'Loss If Stopped')}}else{const f=$('#facts');f.hidden=true;f._k=''}}
 if(cs&&(S.chart>.01||inS)){const a=inS?1:S.chart;const sc=inS?(ui.stock.sc||0):0;const G=chartGeom(cs.reason);const x0=G.x,top=G.y,R={x:x0,y:top-sc,w:G.w,h:G.h};const e=tNow-cs.t0;const m={fw:ease(sstep(.1,.6,e)),e:ease(sstep(.3,.7,e)),s:ease(sstep(.7,1.2,e)),t:ease(sstep(1.1,1.6,e)),raw:{e:sstep(.3,.7,e),s:sstep(.7,1.2,e),t:sstep(1.1,1.6,e)}};
  ctx.save();ctx.globalAlpha=a;const gr=ctx.createLinearGradient(x0-90,0,x0+40,0);gr.addColorStop(0,'rgba(5,5,6,0)');gr.addColorStop(1,'rgba(5,5,6,.86)');ctx.fillStyle=gr;ctx.fillRect(x0-90,0,W-x0+90,H);ctx.restore();
  ctx.save();ctx.beginPath();ctx.rect(0,64,W,H);ctx.clip();lab(cs.head,R.x,92-sc,{a:'left',s:31,al:a,sh:0,mono:1});ctx.font='500 30px "Monaspace Neon"';const tw=ctx.measureText(cs.head).width;lab(cs.sub,R.x+tw+14,91-sc,{a:'left',s:18,w:500,al:a,c:'#dfe3e9',sh:0});
  if(cs.reason){ctx.font='450 16px Geist';const ws=cs.reason.split(' ');let ln='',yy=R.y+R.h+24;let nL=0;for(const w of ws){if(ctx.measureText(ln+' '+w).width>R.w&&ln){if(nL>=2){ln+='…';break}lab(ln,R.x,yy,{a:'left',s:16,w:450,al:a,c:'#dfe3e9',sh:0});nL++;ln=w;yy+=21}else ln=ln?ln+' '+w:w}lab(ln,R.x,yy,{a:'left',s:16,w:450,al:a,c:'#dfe3e9',sh:0})}
  if(cs.s&&R.y+R.h>64){drawChart(cs.s,R,{alpha:inS?Math.max(S.chart,.001):a,lod:1,x:cs.x,m,since:0,label:0,grow:1,hover:null});if(inS&&ui.stock.hx!=null&&S.chart>.5){const pw=R.w-66,fwN=cs.x?FWB*m.fw:0,bw=pw/(cs.s.N+fwN),i=Math.floor((ui.stock.hx-R.x)/bw);if(i>=0&&i<cs.s.N){const b=cs.s.b[i],xx=R.x+(i+.5)*bw;ctx.save();ctx.strokeStyle='rgba(255,255,255,.3)';ctx.beginPath();ctx.moveTo(Math.round(xx)+.5,R.y+12);ctx.lineTo(Math.round(xx)+.5,R.y+R.h-26);ctx.stroke();ctx.restore();const prev=i?cs.s.b[i-1][4]:b[1];const chg=(b[4]/prev-1)*100;lab(`${dateLabel(b[0])}  Open ${b[1].toFixed(2)}  High ${b[2].toFixed(2)}  Low ${b[3].toFixed(2)}  Close ${b[4].toFixed(2)}  ${pct(chg)}`,R.x+6,R.y+R.h-36,{a:'left',s:14,w:520,c:'#f1f3f6'})}}}else if(!cs.s)lab('No Price History In This Snapshot',R.x,R.y+60,{a:'left',s:17,w:500,c:'#b4bac4',sh:0});ctx.restore()}
 hitsDone(hi);
 if(v==='run'){const fe=$('#facts');const o=sstep(.25,.8,S.chart).toFixed(2);if(fe._o!==o){fe.style.opacity=o;fe._o=o}}else if($('#facts')._o){$('#facts').style.opacity='';$('#facts')._o=''}
}
// ---------- Pointer
let drag=null;addEventListener('pointermove',e=>{mx=(e.clientX/W-.5)*2;my=-(e.clientY/H-.5)*2;if(drag&&ui.view==='fleet'){const dx=e.clientX-drag.x;drag.x=e.clientX;ringA-=dx*.0042;ringV=-dx*.25}});
addEventListener('pointerdown',e=>{if(e.target===document.documentElement||e.target===hitsEl||e.target.id==='ov'||e.target.id==='gl'||e.target===document.body)drag={x:e.clientX}});let downAt=null;const onEmpty=e=>e.target===document.documentElement||e.target===hitsEl||e.target===ov||e.target===canvas||e.target===document.body;addEventListener('pointerdown',e=>{downAt=onEmpty(e)?{x:e.clientX,y:e.clientY}:null});addEventListener('pointerup',e=>{drag=null;const dn=downAt;downAt=null;if(!dn||!onEmpty(e)||Math.hypot(e.clientX-dn.x,e.clientY-dn.y)>6||ui.tr)return;if((S.sc||0)>40&&depthOn()){$('#depth').scrollTo({top:0,behavior:'smooth'});return}if(ui.pane&&(ui.view==='desk'||ui.view==='fleet')){closePane();return}if(ui.view==='stock'){closeStock();return}if(ui.view==='desk')exitDesk()});
addEventListener('wheel',e=>{if(ui.view!=='stock')return;const el=$('#inspect');if(el&&!el.contains(e.target))el.scrollTop+=e.deltaY},{passive:true});
// ---------- Loop
let last=performance.now();
function frame(ms){requestAnimationFrame(frame);const dt=clamp((ms-last)/1000,0,.05);last=ms;tNow=ms/1000;fps=lerp(fps,1/Math.max((ms-(frame._l||ms-16))/1000,.001),.05);frame._l=ms;if(run&&!run.paused){run.t+=dt}update(dt);drawGL();drawOverlay()}
document.fonts.ready.then(()=>{renderUI(true);last=performance.now();requestAnimationFrame(frame)});
window.__m={get PS(){return PS},setLens,get SECS(){return SECS},jump,renderUI,startRun,closeStock,get reviewView(){return renderReview},ui,go,S,RUN:()=>RUN,PICK:()=>PICK,PEND,NOTES,DESKS,run:()=>run,seek:v=>{if(run)run.t=v},sceneAt:()=>run&&sceneAt(),fps:()=>fps,DEC,enterDesk,deskById,openStock,pm};
