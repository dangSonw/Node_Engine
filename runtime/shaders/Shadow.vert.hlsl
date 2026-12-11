#include "Wind.hlsli"
cbuffer ShadowTransform : register(b0,space1) { float4x4 transform; float4 origin; float4 wind; };
float4 main(float3 p:TEXCOORD0):SV_Position { return mul(transform,float4(bendPlant(p,origin.xyz,wind.xy),1)); }
