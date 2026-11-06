// Shaders for the Liquid Metal world: the PM mirror with its arms, beads and glass orbs.

export const FSQ = "out vec2 v;void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);v=p;gl_Position=vec4(p*2.-1.,0,1);}";

const ENV = `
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

export const BG = `in vec2 v;out vec4 o;uniform float t,a,sx,z;uniform vec3 tint;float h(vec2 p){return fract(sin(dot(p,vec2(12.9898,78.233)))*43758.5453);}
void main(){vec2 p=v*2.-1.;p.x-=sx;p.x*=a;float g=exp(-dot(p,p)*.62);vec3 c=mix(vec3(.0022,.0023,.0028),vec3(.0125,.0132,.0155)+tint*.022,g);o=vec4(pow(c,vec3(1./2.2))+(h(gl_FragCoord.xy+fract(t))-.5)/255.,1);}`;

export const BV = `layout(location=0)in vec2 a;layout(location=1)in vec3 ip;layout(location=2)in vec2 is;layout(location=3)in vec2 ik;layout(location=4)in vec3 icc;uniform mat4 VW,PR;uniform float focus,aper;out vec2 q;out float core,gw,kind,ia,rad;out vec3 wp,ic;
void main(){vec4 vp=VW*vec4(ip,1);float z=-vp.z;kind=ik.x;ia=ik.y;ic=icc;float coc=kind>.5?0.:min(abs(z-focus)/max(z,.5)*aper,.6);float S=is.x+coc;core=is.x/S;rad=is.x;gw=is.y;q=a*2.;wp=ip;gl_Position=PR*vec4(vp.xy+a*2.*S,vp.z,1);}`;

export const BF = ENV + `in vec2 q;in float core,gw,kind,ia,rad;in vec3 wp,ic;out vec4 o;uniform vec3 E,R,U,F;uniform vec4 PMS;uniform float t;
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

export const BLOB = ENV + `in vec2 v;out vec4 o;uniform vec3 E,R,U,F,uC,uVel;uniform float sy,tanF,asp,sx,t,uRad,uStr,pxs,uBound,uK;uniform vec4 uA[9];uniform vec4 uRip[2];uniform vec3 uOn;uniform vec4 uS[8];uniform vec3 uSC[8];uniform int uSN;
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
