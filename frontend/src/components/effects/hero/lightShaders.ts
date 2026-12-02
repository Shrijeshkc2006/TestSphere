export const vertex = `
attribute vec2 position;
varying vec2 uv;
void main() {
  uv = vec2(position.x * .5 + .5, .5 - position.y * .5);
  gl_Position = vec4(position, 0., 1.);
}`

const shared = `
precision highp float;
varying vec2 uv;
uniform float uTime, uReveal, uRadius;
uniform vec2 uResolution, uMouse;
uniform vec4 uBox;
float hash(vec2 p) {
  vec3 q = fract(p.xyx * vec3(.1031, .1030, .0973));
  q += dot(q, q.yzx + 33.33);
  return fract((q.x+q.y)*q.z);
}
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  f = f*f*(3.-2.*f);
  return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),
             mix(hash(i+vec2(0,1)),hash(i+1.),f.x),f.y);
}
float beamX() {
  return clamp(.65*uResolution.x, uBox.x+uRadius+8., uBox.x+uBox.z-uRadius-8.);
}`

export const atmosphere = shared + `
float fbm(vec2 p) {
  float v=0., a=.5;
  for(int i=0;i<5;i++) {
    v+=a*noise(p);
    p=mat2(.8,-.6,.6,.8)*p*2.03+13.7;
    a*=.5;
  }
  return v;
}
void main() {
  vec2 p=uv*uResolution;
  float height=max(1.,uBox.y), y=clamp(p.y/height,0.,1.);
  float dx=p.x-beamX(), unit=clamp(height,380.,840.);
  float extent=(.07+.23*y*y)*unit;
  float falloff=exp(-abs(dx)/(extent*1.65))*exp(-max(0.,p.y-height)/(unit*.22));
  vec3 base=vec3(.02745,.03529,.05490);
  float t=uTime*.12;
  vec2 q=vec2(abs(dx),p.y)/unit*4.3;
  // Advect away from the source on both sides; keep each bank of fog distinct.
  q.x-=t*.7;
  q.y-=t*.46;
  q.y+=.85*smoothstep(-25.,25.,dx);
  vec2 warp=vec2(noise(q*.85+t*.16),noise(q*.9+vec2(13.,-t*.19)));
  float n=fbm(q+3.5*(warp-.5));
  float body=smoothstep(.22,.74,n)*falloff;
  vec3 cloud=mix(vec3(.031,.074,.169),vec3(.063,.141,.361),smoothstep(.18,.57,n));
  cloud=mix(cloud,vec3(.17,.41,.91),smoothstep(.48,.82,n)*exp(-abs(dx)/(extent*1.8)));
  vec3 color=mix(base,cloud,clamp(body*1.8,0.,.94));
  color+=vec3(.016,.047,.14)*falloff*(.3+n);
  float reveal=(1.-smoothstep(10.,clamp(unit*.42,140.,290.),length(p-uMouse)))*uReveal;
  vec2 grid=abs(fract(p/64.+.5)-.5)*64.;
  float lines=1.-smoothstep(.45,2.1,min(grid.x,grid.y));
  float crosshair=(1.-smoothstep(.5,2.,min(grid.x,grid.y)))*(1.-smoothstep(2.,6.,max(grid.x,grid.y)));
  color+=reveal*(vec3(.073,.11,.17)*lines+vec3(.15,.19,.25)*crosshair+vec3(.035,.05,.08)*n);
  gl_FragColor=vec4(color,1.);
}`;

export const liquid = shared + `
void main() {
  vec2 p=uv*uResolution;
  float axis=beamX(), top=uBox.y, r=uRadius;
  float across=p.x-axis, dx=abs(across), dy=p.y-top;
  float dir=across<0.?-1.:1.;
  float endX=dir<0.?uBox.x:uBox.x+uBox.z;
  float reach=abs(endX-axis)-r;
  // Closest point and accumulated arc length on the split flow path.
  vec2 local=vec2(dx-reach,dy-r);
  float angle=clamp(atan(local.x,max(.0001,-local.y)),0.,1.5707963);
  float d, station;
  if(dx<=reach) {
    d=abs(dy);
    station=top+dx;
  } else if(dy<r) {
    d=length(local-r*vec2(sin(angle),-cos(angle)));
    station=top+reach+r*angle;
  } else {
    d=abs(dx-reach-r);
    station=top+reach+r*1.5707963+dy-r;
  }
  // Blend a filled meniscus between trunk and surface, instead of tracing two lines.
  float joinSize=clamp(uBox.z*.066,25.,88.);
  if(dy<0.) {
    float weight=clamp(.5+.5*(d-dx)/joinSize,0.,1.);
    d=mix(d,dx,weight)-joinSize*weight*(1.-weight);
    station=mix(station,p.y,weight);
  }
  float fade=1.-smoothstep(.25*uBox.w,.60*uBox.w,max(0.,dy));
  if(d>110. || fade<=0.) { gl_FragColor=vec4(0.);return; }
  vec2 boxHalf=uBox.zw*.5;
  vec2 b=abs(p-(uBox.xy+boxHalf))-boxHalf+r;
  float sdf=length(max(b,0.))+min(max(b.x,b.y),0.)-r;
  float boundary=smoothstep(-5.,.2,sdf);
  float phase=(station-uTime*58.)*.024;
  float swell=noise(vec2(phase,.7));
  float grain=noise(vec2(phase*2.03,d*.19+2.));
  float nearSurface=exp(-abs(dy)/55.);
  float thickness=mix(3.5,7.+4.5*swell,nearSurface)*mix(.8,1.12,grain);
  float distanceOut=max(0.,d);
  float core=exp(-pow(distanceOut/thickness,1.55));
  float ice=exp(-distanceOut/(thickness*2.3));
  float diffuse=exp(-distanceOut/(17.+13.*swell));
  vec3 light=mix(vec3(.086,.361,1.),vec3(.259,.604,1.),ice);
  light=mix(light,vec3(.604,.812,1.),ice);
  light=mix(light,vec3(.929,.973,1.),core*(.92+.08*grain));
  float transport=.73+.27*smoothstep(.18,.8,swell);
  float alpha=clamp(.59*diffuse*transport+.46*ice*transport+.39*core,0.,1.)*boundary*fade;
  gl_FragColor=vec4(light*alpha,alpha);
}`;
