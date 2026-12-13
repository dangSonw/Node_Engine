#include "Atmosphere.hlsli"
cbuffer Air : register(b0,space3) {
    float4x4 inverseVP;
    float4 settings,horizon,zenith,sun,direction;
    float4 weather; // overcast, lightning pulse, wind XZ in m/s
    float4 storm;   // seed, strike index, intensity, reserved
};
float hash(float2 p) {
    float3 q=frac(p.xyx*float3(.1031,.1030,.0973));
    q+=dot(q,q.yzx+33.33);
    return frac((q.x+q.y)*q.z);
}
float noise(float2 p) {
    float2 i=floor(p),f=frac(p); f=f*f*(3-2*f);
    return lerp(lerp(hash(i),hash(i+float2(1,0)),f.x),lerp(hash(i+float2(0,1)),hash(i+1),f.x),f.y);
}

float2 cloudOctave(float2 p) {
    // Rotate each octave to break up the grid of the value noise.
    return float2(1.64*p.x-1.23*p.y,1.23*p.x+1.64*p.y);
}

float3 stormClouds(float3 ray,float3 sky,float sunAngle) {
    float overcast=weather.x;
    float2 projected=ray.xz/(.10+ray.y);
    float2 drift=weather.zw*settings.z;
    float2 origin=37*float2(hash(float2(storm.x,3)),hash(float2(storm.x,7)));

    // Project onto two decks in metres. Higher clouds move farther per
    // second but subtend a smaller angle, so the lower scud overtakes them.
    float2 high=(projected*1650-drift*1.25)/950+origin;
    float2 low=(projected*480-drift)/330-origin;
    float veil=.65*noise(high)+.35*noise(cloudOctave(high));
    float body=noise(low);
    float2 curl=cloudOctave(low)+float2(veil,body)+settings.z*float2(.003,-.002);
    float2 detail=cloudOctave(curl);
    float2 wisps=cloudOctave(detail);
    float density=.44*body+.27*noise(curl)+.16*noise(detail)
                 +.09*noise(wisps)+.04*noise(cloudOctave(wisps));
    float depth=density+.25*(veil-.5)+.15*overcast;
    float cover=smoothstep(.35,.70,depth);

    // Estimate the sun-facing slope of the broad billows. Light penetrates
    // thin edges while thicker clouds shade the turbulent underside.
    float slope=body-noise(low+.18*direction.xz);
    float rim=saturate(.5+2.6*slope)*exp(-2*sunAngle);
    float3 ambient=lerp(zenith.rgb,horizon.rgb,.62);
    float3 back=lerp(horizon.rgb,ambient,.35+.55*veil);
    float3 under=ambient*(1.15-.85*smoothstep(.40,.90,depth)+.65*slope);
    under*=1-.22*storm.z;
    float3 clouds=lerp(back,under,cover);
    clouds+=sun.rgb*sun.w*.22*rim*(1-.92*cover);
    float haze=smoothstep(0,.24,ray.y);
    clouds=lerp(horizon.rgb,clouds,haze);
    float opacity=1-(1-cover)*(1-smoothstep(.18,.70,veil+.20*overcast));
    return lerp(sky,clouds,overcast*lerp(1,opacity,haze));
}

// Piecewise linear displacement keeps sharp kinks at every scale.
float jagged(float t,float key) {
    float i=floor(t);
    return lerp(hash(float2(i,key)),hash(float2(i+1,key)),frac(t))-.5;
}

float boltPath(float t,float key) {
    return .095*jagged(5*t,key)+.043*jagged(13*t,key+1)
          +.018*jagged(37*t,key+2)+.007*jagged(89*t,key+3);
}

float filament(float distanceToBolt,float pixelWidth) {
    float d=abs(distanceToBolt);
    float core=1-smoothstep(.0004,.0009+pixelWidth,d);
    return 4*core*min(1,.0016/pixelWidth)+.65*exp(-240*d)+.14*exp(-55*d);
}

float3 lightning(float3 ray) {
    float2 strike=storm.xy;
    float azimuth=6.2831853*hash(strike+float2(17,23));
    float2 forward=float2(sin(azimuth),-cos(azimuth));
    float x=dot(ray.xz,float2(-forward.y,forward.x));
    float pixelWidth=max(fwidth(x),.0001);
    float height=.21+.18*hash(strike+9);
    float3 source=float3(forward.x*sqrt(1-height*height),height,forward.y*sqrt(1-height*height));
    float3 delta=ray-source;
    float glow=exp(-12*dot(delta,delta));
    float energy=.9*glow;
    float t=ray.y/height;
    // Restrict the fine displacement work to a small arc around the strike.
    [branch] if (t>0 && t<1.1 && dot(ray.xz,forward)>.8 && abs(x)<.30) {
        float key=128*hash(strike+13);
        float trunk=filament(x-boltPath(t,key),pixelWidth);
        float split=.52+.33*hash(strike+31);
        float u=saturate((split-t)/.44);
        float side=hash(strike+5)<.5 ? -1 : 1;
        float fork=boltPath(split,key)+side*.13*u
                  +sqrt(u)*(.045*jagged(u*8,key+4)+.015*jagged(u*29,key+5));
        float branchLight=filament(x-fork,pixelWidth)*(1-u)*smoothstep(0,.025,u);
        float fade=smoothstep(0,.08,t)*(1-smoothstep(.79,1.1,t));
        energy+=fade*(trunk+.42*branchLight);
    }
    return float3(.69,.81,1)*energy*weather.y*smoothstep(0,.055,ray.y);
}

float4 main(float4 pos:SV_Position,float2 ndc:TEXCOORD0):SV_Target0 {
    float4 a=mul(inverseVP,float4(ndc,0,1)), b=mul(inverseVP,float4(ndc,.99,1));
    float3 ray=normalize(b.xyz/b.w-a.xyz/a.w);
    float3 rgb=airGradient(ray,horizon.rgb,zenith.rgb);
    float2 p=ray.xz/(.13+max(ray.y,0))*float2(2,3)+float2(settings.z*.011,0);
    float cloud=noise(p)*.52+noise(p*2.03)*.28+noise(p*4.11)*.14+noise(p*8.3)*.06;
    float cover=smoothstep(.48,.73,cloud)*smoothstep(0,.22,ray.y);
    float angle=length(ray-direction.xyz);
    float edge=max(fwidth(angle),.00035);
    float disc=1-smoothstep(.00465-edge,.00465+edge,angle);
    rgb+=sun.rgb*sun.w*(.15*exp(-angle*7)+.40*exp(-angle*65)+4.5*disc);
    float3 cloudLight=lerp(zenith.rgb*.85,horizon.rgb*1.2,.55+.4*exp(-angle*2));
    rgb=lerp(rgb,cloudLight,.72*cover);
    float2 star=ray.xz/(1+abs(ray.y))*320;
    float starPoint=1-smoothstep(.025,.27,length(frac(star)-.5));
    rgb+=direction.w*starPoint*step(.985,hash(floor(star)))*smoothstep(0,.25,ray.y)*(1-cover);
    [branch] if (weather.x>0 && ray.y>0)
        rgb=stormClouds(ray,rgb,angle);
    [branch] if (weather.y>0)
        rgb+=lightning(ray);
    // The implicit Day sky fades in from the linear scene clear color.
    return float4(lerp(float3(.003333,.004809,.007454),rgb,settings.w),1);
}
