[[vk::combinedImageSampler]] Texture2D<float> zbuffer:register(t0,space2);
[[vk::combinedImageSampler]] SamplerState nearest:register(s0,space2);
[[vk::combinedImageSampler]] Texture2D<float> shelterDepth:register(t1,space2);
[[vk::combinedImageSampler]] SamplerState shelterSampler:register(s1,space2);
[[vk::combinedImageSampler]] Texture2D<float4> particleSheet:register(t2,space2);
[[vk::combinedImageSampler]] SamplerState sheetSampler:register(s2,space2);
#include "Shelter.hlsli"
cbuffer Frame:register(b0,space3){float4x4 inv;float4 dimensions;float4x4 shelterMatrix;};
float4 main(float4 pos:SV_Position,float4 color:TEXCOORD0,float2 uv:TEXCOORD1,float3 world:TEXCOORD2,float2 style:TEXCOORD3):SV_Target0 {
    float2 screen=pos.xy/dimensions.xy; float z=zbuffer.SampleLevel(nearest,screen,0);
    if(pos.z>z) discard;
    if (dimensions.z > 0 && sheltered(world, shelterMatrix, .0001)) discard;
    float4 hit=mul(inv,float4(screen*float2(2,-2)+float2(-1,1),z,1));
    float gap=length(hit.xyz/hit.w-world);
    if(style.x<0) {
        color*=particleSheet.SampleLevel(sheetSampler,uv,0);
    } else {
        float shape=style.x>0?abs(uv.y):length(uv);
        if(style.x>1) color.a*=saturate(1-uv.x*uv.x);
        color.a*=saturate(1-shape*shape);
    }
    color.a*=saturate(gap/max(.0001,style.y));
    return color;
}
