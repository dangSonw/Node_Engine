[[vk::combinedImageSampler]] Texture2D<float> LightDepth:register(t3,space2);
[[vk::combinedImageSampler]] SamplerState ShadowSampler:register(s3,space2);
cbuffer Shadows:register(b2,space3) {
    float4x4 cascadeMatrix[3];
    float4 splits;
    float4 viewDepth;
    float4 shadowSettings;
    float4 lightCone[4];
};
int cascadeIndex(float3 world) {
    float d=dot(viewDepth,float4(world,1));
    return d<splits.x?0:(d<splits.y?1:(d<splits.z?2:-1));
}
float visibility(float3 world,float ndotl,int c) {
    if(c<0) return 1;
    float4 q=mul(cascadeMatrix[c],float4(world,1));
    float3 p=q.xyz/q.w;
    float2 uv=p.xy*float2(.5,-.5)+.5;
    if(any(uv<0)||any(uv>1)||p.z<0||p.z>1) return 1;
    float bias=shadowSettings.z*(1.5-ndotl);
    float lit=0;
    [unroll] for(int y=-1;y<=1;++y) [unroll] for(int x=-1;x<=1;++x) {
        float2 tile=clamp(uv+float2(x,y)*shadowSettings.y,shadowSettings.y*.5,1-shadowSettings.y*.5);
        tile.x=(c+tile.x)/3;
        lit+=p.z-bias<=LightDepth.SampleLevel(ShadowSampler,tile,0)?1:0;
    }
    return lit/9;
}
