[[vk::combinedImageSampler]] Texture2D<float> zbuffer:register(t0,space2);
[[vk::combinedImageSampler]] SamplerState nearest:register(s0,space2);
cbuffer Volume:register(b0,space3){float4x4 inv;float4 dimensions;float4x4 local;float4 eye,tint,settings;};
float4 main(float2 uv:TEXCOORD0):SV_Target0{
    float z=zbuffer.SampleLevel(nearest,uv,0);
    float4 w=mul(inv,float4(uv*float2(2,-2)+float2(-1,1),z,1));
    float3 world=w.xyz/w.w;
    float3 end=mul(local,float4(world,1)).xyz;
    float alpha=0;
    if(settings.x<.5){
        float circle=length(end.xz);
        alpha=(1-smoothstep(.66,1,circle))*(1-smoothstep(.8,1,abs(end.y)));
    }else{
        float3 start=mul(local,eye).xyz;
        float3 delta=end-start;
        float3 d=float3(delta.x>=0?1:-1,delta.y>=0?1:-1,delta.z>=0?1:-1)*max(abs(delta),.000001);
        float3 a=(-1-start)/d,b=(1-start)/d;
        float3 lo=min(a,b),hi=max(a,b);
        float enter=max(0,max(lo.x,max(lo.y,lo.z)));
        float exit=min(1,min(hi.x,min(hi.y,hi.z)));
        alpha=1-exp(-settings.y*max(0,exit-enter)*length(world-eye.xyz));
    }
    return float4(tint.rgb,tint.a*alpha);
}
