// Accumulate HDR samples before tone mapping. History alpha stores linear depth.
#define IMAGE(N,T) [[vk::combinedImageSampler]] Texture2D<float4> N:register(t##T,space2); [[vk::combinedImageSampler]] SamplerState N##S:register(s##T,space2);
IMAGE(Scene,0) IMAGE(Motion,1) IMAGE(History,2)
#define READ(N,U) N.SampleLevel(N##S,U,0)
cbuffer Temporal : register(b0,space3) { float4 settings, correction; };

float4 main(float2 uv:TEXCOORD0) : SV_Target0 {
    float3 current=READ(Scene,uv).rgb;
    float4 center=READ(Motion,uv);
    if(settings.z==0 || (center.z<=0 && center.w>0)) return float4(current,center.w);
    // Dilate the nearest foreground velocity across a one-pixel silhouette.
    // A jittered sample can miss a fine stem even when the pixel covers it.
    float4 motion=center;
    float3 lo=current,hi=current,sum=0;
    bool edge=false;
    [unroll] for(int y=-1;y<=1;++y)
    [unroll] for(int x=-1;x<=1;++x) {
        float2 sampleUV=uv+float2(x,y)*settings.xy;
        float3 neighbor=READ(Scene,sampleUV).rgb;
        float4 nearby=READ(Motion,sampleUV);
        edge=edge || abs(nearby.w-center.w)>max(.003,.02*center.w);
        if(nearby.w>0 && (motion.w==0 || nearby.w<motion.w)) motion=nearby;
        lo=min(lo,neighbor);
        hi=max(hi,neighbor);
        sum+=neighbor;
    }
    if(motion.z<=0) return float4(current,center.w);
    // Accumulation lives on a stable pixel grid. Remove the sample pattern
    // from the velocity measured by the two jittered projections.
    float2 velocity=motion.xy+correction.xy*settings.xy;
    float2 oldUV=uv+velocity;
    if(any(oldUV<=0) || any(oldUV>=1)) return float4(current,center.w);
    float4 old=READ(History,oldUV);
    // Sample one depth for rejection. Filtering across a silhouette would mix two surfaces.
    float depth=History.Load(int3(int2(oldUV/settings.xy),0)).a;
    bool revealed=abs(depth-motion.z)>max(.003,.02*motion.z);
    if(revealed && !edge) return float4(current,center.w);
    if(edge) current=lerp(current,sum/9,.22);
    float3 clipped=clamp(old.rgb,lo,hi);
    float speed=length(velocity/settings.xy);
    float trust=lerp(.87,.48,saturate(speed/12));
    if(revealed) trust=min(trust,.62);
    float change=length(current-clipped)/max(.05,length(current)+length(clipped));
    trust*=1-.22*saturate(change);
    return float4(lerp(current,clipped,trust),center.w);
}
