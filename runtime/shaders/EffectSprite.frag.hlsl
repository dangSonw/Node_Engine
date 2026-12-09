[[vk::combinedImageSampler]] Texture2D<float> zbuffer:register(t0,space2);
[[vk::combinedImageSampler]] SamplerState nearest:register(s0,space2);
cbuffer Frame:register(b0,space3){float4x4 inv;float4 dimensions;};
float4 main(float4 pos:SV_Position,float4 color:TEXCOORD0,float2 uv:TEXCOORD1,float3 world:TEXCOORD2,float2 style:TEXCOORD3):SV_Target0 {
    float2 screen=pos.xy/dimensions.xy; float z=zbuffer.SampleLevel(nearest,screen,0);
    if(pos.z>z) discard;
    float4 hit=mul(inv,float4(screen*float2(2,-2)+float2(-1,1),z,1));
    float gap=length(hit.xyz/hit.w-world);
    float shape=style.x>0?abs(uv.y):length(uv);
    color.a*=saturate(1-shape*shape)*saturate(gap/max(.0001,style.y));
    return color;
}
