#include "Atmosphere.hlsli"
cbuffer Air : register(b0,space3) {
    float4x4 inverseVP;
    float4 settings,horizon,zenith,sun,direction;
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
    return float4(rgb,1);
}
