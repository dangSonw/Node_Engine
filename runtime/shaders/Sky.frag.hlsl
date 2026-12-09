#include "Environment.hlsli"
[[vk::combinedImageSampler]] Texture2D<float4> Atlas : register(t0,space2);
[[vk::combinedImageSampler]] SamplerState LinearSampler : register(s0,space2);
cbuffer Sky : register(b0,space3) { float4x4 inverseVP; float4 settings; };
float4 main(float4 pos : SV_Position, float2 ndc : TEXCOORD0) : SV_Target0 {
    float4 nearPoint=mul(inverseVP,float4(ndc,0,1));
    float4 farPoint=mul(inverseVP,float4(ndc,.99,1));
    float3 ray=normalize(farPoint.xyz/farPoint.w-nearPoint.xyz/nearPoint.w);
    return float4(Atlas.SampleLevel(LinearSampler,EnvironmentUV(ray,0,settings.y),0).rgb*settings.x,1);
}
