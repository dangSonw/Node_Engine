[[vk::combinedImageSampler]] Texture2D<float4> image:register(t0,space2);
[[vk::combinedImageSampler]] SamplerState linearSampler:register(s0,space2);
cbuffer Settings:register(b0,space3){float4 plane;float4 tint;};
float4 main(float3 world:TEXCOORD0,float4 color:TEXCOORD1,float2 uv:TEXCOORD2):SV_Target0{
    clip(dot(plane,float4(world,1))-.0001);
    float4 c=image.Sample(linearSampler,uv)*tint*color;clip(c.a-.01);return float4(c.rgb,1);
}
