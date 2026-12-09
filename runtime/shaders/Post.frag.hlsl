[[vk::combinedImageSampler]] Texture2D<float4> Scene : register(t0,space2);
[[vk::combinedImageSampler]] SamplerState LinearClamp : register(s0,space2);
cbuffer Post : register(b0,space3) {
    float4 optics; // exposure multiplier, bloom strength, luminance threshold, saturation
    float4 screen; // inverse source size, FXAA, contrast
};
float3 sampleScene(float2 uv) { return Scene.SampleLevel(LinearClamp,uv,0).rgb; }
float luma(float3 c) { return dot(c,float3(.2126,.7152,.0722)); }
float3 bright(float2 uv) {
    float3 c=sampleScene(uv);
    float y=luma(c);
    return c*(max(y-optics.z,0)/max(y,.0001));
}
float3 film(float3 x) {
    x=max(x,0);
    return saturate((x*(2.51*x+.03))/(x*(2.43*x+.59)+.14));
}
float4 main(float2 uv:TEXCOORD0) : SV_Target0 {
    float3 color=sampleScene(uv);
    if(screen.z>0) {
        float2 d=screen.xy;
        float nw=luma(film(sampleScene(uv-d)*optics.x)), ne=luma(film(sampleScene(uv+float2(d.x,-d.y))*optics.x));
        float sw=luma(film(sampleScene(uv+float2(-d.x,d.y))*optics.x)), se=luma(film(sampleScene(uv+d)*optics.x));
        float mid=luma(film(color*optics.x));
        float low=min(mid,min(min(nw,ne),min(sw,se))), high=max(mid,max(max(nw,ne),max(sw,se)));
        if(high-low>max(.0312,high*.125)) {
            float2 dir=float2(sw+se-nw-ne,nw+sw-ne-se);
            float reduce=max((nw+ne+sw+se)*.03125,.0078125);
            dir=clamp(dir/(min(abs(dir.x),abs(dir.y))+reduce),-8,8)*d;
            float3 a=.5*(sampleScene(uv-dir/6)+sampleScene(uv+dir/6));
            float3 b=.5*a+.25*(sampleScene(uv-dir*.5)+sampleScene(uv+dir*.5));
            float lb=luma(film(b*optics.x));
            color=(lb<low || lb>high)?a:b;
        }
    }
    if(optics.y>0) {
        float3 halo=0;
        [unroll] for(int y=-2;y<=2;++y)
        [unroll] for(int x=-2;x<=2;++x)
            halo+=bright(uv+float2(x,y)*screen.xy*2.5)*((3-abs(x))*(3-abs(y))/81.);
        color+=halo*optics.y;
    }
    color=film(color*optics.x);
    color=lerp(luma(color).xxx,color,optics.w);
    return float4(saturate((color-.18)*screen.w+.18),1);
}
