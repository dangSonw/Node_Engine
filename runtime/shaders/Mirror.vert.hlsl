#include "Wind.hlsli"
cbuffer Matrices:register(b0,space1){float4x4 vp; float4x4 model; float4 wind;};
struct V {float3 world:TEXCOORD0; float4 color:TEXCOORD1; float2 uv:TEXCOORD2; float4 pos:SV_Position;};
V main(float3 p:TEXCOORD0,float4 color:TEXCOORD1,float2 uv:TEXCOORD2) {
    p=bendPlant(p,mul(model,float4(0,0,0,1)).xyz,wind.xy);
    V v; float4 w=mul(model,float4(p,1)); v.world=w.xyz; v.pos=mul(vp,w); v.color=color; v.uv=uv; return v;
}
