#include "Wind.hlsli"
#include "Water.hlsli"
cbuffer Transform : register(b0, space1) {
    float4x4 viewProjection;
    float4 uvTransform;
    float4 waveFlags;
    float4x4 models[62];
};
#ifdef TEMPORAL
cbuffer Previous : register(b2, space1) {
    float4x4 previousVP;
    float4 previousWind;
    float4x4 previousModels[62];
};
#endif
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
#ifdef TEMPORAL
    float4 PreviousClip : TEXCOORD5;
    float4 CurrentClip : TEXCOORD6;
#endif
    float4 Position : SV_Position;
};
#ifdef SKIN_BATCH
// An animated model is expanded to a triangle list. The vertex base for
// each instance includes both the pose slice and the part's first vertex.
ByteAddressBuffer skinVertices : register(t0, space0);
#ifdef TEMPORAL
cbuffer SkinRanges : register(b3, space1) {
#else
cbuffer SkinRanges : register(b2, space1) {
#endif
    uint4 firstVertices[16];
};
Output main(uint vertex : SV_VertexID, uint instance : SV_InstanceID) {
    uint first = firstVertices[instance / 4][instance % 4];
    uint offset = (first + vertex) * 52;
    Input input;
    input.Position = asfloat(skinVertices.Load3(offset));
    input.Color = asfloat(skinVertices.Load4(offset + 12));
    input.UV = asfloat(skinVertices.Load2(offset + 28));
    float4 face = asfloat(skinVertices.Load4(offset + 36));
    input.Shade = face.x;
    input.Normal = face.yzw;
#else
Output main(Input input, uint instance : SV_InstanceID) {
#endif
    Output output;
    float4x4 model = models[instance];
#ifdef SKIN_BATCH
    const bool water=false;
#else
    bool water=waveFlags.x!=0;
#endif
    float crest=0;
    if(water) {
        float2 p=input.Position.xz;
        float4 wave=waterSample(p,waveFlags.w);
        input.Position+=wave.xyz;
        input.Normal=normalize(waterNormal(p,waveFlags.w));
        crest=wave.w;
    }
#ifdef TEMPORAL
    float4x4 oldModel=previousModels[instance];
    float3 oldPosition=bendPlant(input.Position,mul(oldModel,float4(0,0,0,1)).xyz,previousWind.xy);
    output.PreviousClip=mul(previousVP,mul(oldModel,float4(oldPosition,1)));
#endif
    input.Position=bendPlant(input.Position,mul(model,float4(0,0,0,1)).xyz,waveFlags.yz);
    float4 world = mul(model, float4(input.Position, 1));
    output.Position = mul(viewProjection, world);
#ifdef TEMPORAL
    output.CurrentClip=output.Position;
#endif
    output.Color = input.Color;
    output.UV = water ? input.UV : input.UV * uvTransform.xy + uvTransform.zw;
    output.Shade = water ? crest : input.Shade;
    output.WorldPosition = world.xyz;
    float3 x=mul(model,float4(1,0,0,0)).xyz, y=mul(model,float4(0,1,0,0)).xyz, z=mul(model,float4(0,0,1,0)).xyz;
    float3 cofactor=cross(y,z)*input.Normal.x + cross(z,x)*input.Normal.y + cross(x,y)*input.Normal.z;
    output.WorldNormal=normalize(dot(x,cross(y,z))<0 ? -cofactor : cofactor);
    return output;
}
