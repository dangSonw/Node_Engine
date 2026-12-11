#include "Ripples.hlsli"
#include "Atmosphere.hlsli"
#include "Environment.hlsli"
#define WATER_SPACE space3
#include "Water.hlsli"
#define IMAGE(N,T) [[vk::combinedImageSampler]] Texture2D<float4> N:register(t##T,space2); [[vk::combinedImageSampler]] SamplerState N##S:register(s##T,space2);
IMAGE(Scene,0) IMAGE(Depth,1) IMAGE(Half,2) IMAGE(Quarter,3) IMAGE(Planar,4) IMAGE(History,5) IMAGE(Probe,6)
#define READ(N,U) N.SampleLevel(N##S,U,0)
cbuffer Reflect:register(b0,space3) {
    float4x4 inv,vp,previous,local;
    float4 eye,plane,bounds,options,env,horizon,zenith,sun,direction;
};
float2 screen(float4 h){return h.xy/h.w*float2(.5,-.5)+.5;}
float3 world(float2 uv,float z){float4 h=mul(inv,float4(uv*float2(2,-2)+float2(-1,1),z,1));return h.xyz/h.w;}
float4 main(float2 uv:TEXCOORD0):SV_Target0{
    float depth=READ(Depth,uv).r;
    float4 source=READ(Scene,uv);
    float3 base=source.rgb;
    if(env.z>0 && source.a>.01) return float4(base,0);
    float3 pos=world(uv,depth);
    if(depth>=1) return float4(base,0);
    float4 l=mul(local,float4(pos,1));
    float3 I=normalize(pos-eye.xyz);
    if(abs(dot(float4(pos,1),plane))>options.w || any(l.xz<bounds.xy) || any(l.xz>bounds.zw) || dot(I,plane.xyz)>-.002)
        return float4(base,0);
    float3 normal=plane.xyz;
    if(waterPeriod.x>0 && waterPeriod.y>0) {
        float h=waterPeriod.x/32;
        float3 dx=float3(2*h,0,0)+waterSample(l.xz+float2(h,0)).xyz-waterSample(l.xz-float2(h,0)).xyz;
        float3 dz=float3(0,0,2*h)+waterSample(l.xz+float2(0,h)).xyz-waterSample(l.xz-float2(0,h)).xyz;
        normal=normalize(mul(cross(dz,dx),(float3x3)local));
    }
    if(waterPeriod.z>0) normal=rippleNormal(normal,pos.xz,waterPeriod.w,waterPeriod.z);
    float3 ray=reflect(I,normal);
    float3 reflected=env.x>0?READ(Probe,EnvironmentUV(ray,1,env.y)).rgb*env.x:lerp(float3(.05,.11,.16),float3(.4,.6,.8),saturate(ray.y));
    float3 skyBase=sun.w>0?airGradient(ray,horizon.rgb,zenith.rgb):reflected;
    float2 offset=screen(mul(vp,float4(pos+ray,1)))-screen(mul(vp,float4(pos+reflect(I,plane.xyz),1)));
    float4 mirror=READ(Planar,saturate(uv+clamp(offset,-.04,.04)));
    if(sun.w>0) {
        reflected=airGradient(ray,horizon.rgb,zenith.rgb);
        mirror.rgb=airFog(mirror.rgb*(zenith.w*.5+sun.rgb*sun.w*.17),pos,eye.xyz,horizon);
    }
    reflected=lerp(reflected,mirror.rgb,mirror.a);
    if(options.y>0) {
        float travel=.08, last=0;
        [loop] for(int i=0;i<64;++i) {
            float3 samplePos=pos+ray*travel+plane.xyz*.025;
            float4 h=mul(vp,float4(samplePos,1));
            float2 xy=screen(h);
            if(h.w<=0 || any(xy<=0)||any(xy>=1)) break;
            float z=h.z/h.w;
            float coarse=READ(Quarter,xy).r;
            float stepSize=max(.035,.035*travel);
            if(z<coarse) {last=travel; travel+=stepSize*4;continue;}
            if(z<READ(Half,xy).r){last=travel;travel+=stepSize*2;continue;}
            float d=READ(Depth,xy).r;
            if(z>=d && d<1) {
                float a=last,b=travel;
                [unroll] for(int j=0;j<5;++j) {
                    float t=(a+b)*.5;float4 q=mul(vp,float4(pos+ray*t+plane.xyz*.025,1));
                    if(q.z/q.w>=READ(Depth,screen(q)).r)b=t;else a=t;
                }
                float3 end=pos+ray*b+plane.xyz*.025;float2 hit=screen(mul(vp,float4(end,1)));
                float3 surface=world(hit,READ(Depth,hit).r);
                if(length(end-surface)<max(options.w*3,.08) && dot(float4(surface,1),plane)>.04){
                    float edge=saturate(16*min(min(hit.x,1-hit.x),min(hit.y,1-hit.y)));
                    reflected=lerp(reflected,READ(Scene,hit).rgb,edge);break;
                }
            }
            last=travel;travel+=stepSize;
        }
    }
    float3 current=lerp(base,reflected,options.x);
    if(env.z>0) {
        // Replace the sky already reflected by the water with the local reflection.
        float fresnel=.0204+.9796*pow(1-saturate(dot(normal,-I)),5);
        current=max(base+(reflected-skyBase)*options.x*fresnel,0);
    }
    float4 lastClip=mul(previous,float4(pos,1));float2 old=screen(lastClip);
    if(options.z>0 && lastClip.w>0 && all(old>0)&&all(old<1)){
        float4 sample=READ(History,old);
        if(abs(sample.a-lastClip.w)<max(.05,.015*lastClip.w))
            current=lerp(current,clamp(sample.rgb,current-.1,current+.1),options.z);
    }
    return float4(current,mul(vp,float4(pos,1)).w);
}
