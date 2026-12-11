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
float sampleCascade(float3 world,float ndotl,int c) {
    if(c<0) return 1;
    float4 q=mul(cascadeMatrix[c],float4(world,1));
    float3 p=q.xyz/q.w;
    float2 uv=p.xy*float2(.5,-.5)+.5;
    if(any(uv<0)||any(uv>1)||p.z<0||p.z>1) return 1;
    float bias=shadowSettings.z*(1.5-ndotl);
    float lit=0;
    if(splits.w>0) {
        // Reconstruct a continuous tent from point depth comparisons inside this tile.
        float2 pos=uv/shadowSettings.y-.5;
        float2 center=floor(pos), phase=frac(pos);
        [unroll] for(int j=-1;j<=2;++j) [unroll] for(int i=-1;i<=2;++i) {
            float2 tap=float2(i,j);
            float2 weight=max(2-abs(tap-phase),0);
            float2 tile=clamp((center+tap+.5)*shadowSettings.y,shadowSettings.y*.5,1-shadowSettings.y*.5);
            tile.x=(c+tile.x)/3;
            lit+=weight.x*weight.y*(p.z-bias<=LightDepth.SampleLevel(ShadowSampler,tile,0)?1:0);
        }
        return lit/16;
    }
    [unroll] for(int y=-1;y<=1;++y) [unroll] for(int x=-1;x<=1;++x) {
        float2 tile=clamp(uv+float2(x,y)*shadowSettings.y,shadowSettings.y*.5,1-shadowSettings.y*.5);
        tile.x=(c+tile.x)/3;
        lit+=p.z-bias<=LightDepth.SampleLevel(ShadowSampler,tile,0)?1:0;
    }
    return lit/9;
}

float visibility(float3 world,float ndotl,int c) {
    float lit=sampleCascade(world,ndotl,c);
    if(c<0 || splits.w==0) return lit;
    float start=c==0?0:splits[c-1];
    float t=smoothstep(lerp(start,splits[c],.9),splits[c],dot(viewDepth,float4(world,1)));
    if(t>0) lit=lerp(lit,c<2?sampleCascade(world,ndotl,c+1):1,t);
    return lit;
}
