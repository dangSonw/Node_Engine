#include "Water.hlsli"
cbuffer Transform : register(b0, space1) {
    float4x4 viewProjection;
    float4 uvTransform;
    float4 waveFlags;
    float4x4 models[64];
};
struct Input {
    float3 Position : TEXCOORD0;
    float4 Color : TEXCOORD1;
    float2 UV : TEXCOORD2;
    float Shade : TEXCOORD3;
    float3 Normal : TEXCOORD4;
};
struct Output {
    float4 Color : TEXCOORD0;
    float2 UV : TEXCOORD1;
    float Shade : TEXCOORD2;
    float3 WorldPosition : TEXCOORD3;
    float3 WorldNormal : TEXCOORD4;
    float4 Position : SV_Position;
};
Output main(Input input, uint instance : SV_InstanceID) {
    Output output;
    float4x4 model = models[instance];
    bool water=waveFlags.x!=0;
    float crest=0;
    if(water) {
        float2 p=input.Position.xz;
        float4 wave=waterSample(p);
        float h=waterPeriod.x/32;
        float3 dx=float3(2*h,0,0)+waterSample(p+float2(h,0)).xyz-waterSample(p-float2(h,0)).xyz;
        float3 dz=float3(0,0,2*h)+waterSample(p+float2(0,h)).xyz-waterSample(p-float2(0,h)).xyz;
        input.Position+=wave.xyz;
        input.Normal=normalize(cross(dz,dx));
        crest=wave.w;
    }
    float4 world = mul(model, float4(input.Position, 1));
    output.Position = mul(viewProjection, world);
    output.Color = input.Color;
    output.UV = water ? input.UV : input.UV * uvTransform.xy + uvTransform.zw;
    output.Shade = water ? crest : input.Shade;
    output.WorldPosition = world.xyz;
    output.WorldNormal = normalize(mul(model, float4(input.Normal, 0)).xyz);
    return output;
}
