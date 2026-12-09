[[vk::combinedImageSampler]] Texture2D<float> inputDepth:register(t0,space2);
[[vk::combinedImageSampler]] SamplerState nearSampler:register(s0,space2);
cbuffer DepthSize:register(b0,space3){int4 size;};
float main(float4 p:SV_Position):SV_Target0{
    int2 xy=int2(p.xy)*2;
    float z=1;
    [unroll] for(int y=0;y<2;++y) [unroll] for(int x=0;x<2;++x)
        z=min(z,inputDepth.SampleLevel(nearSampler,(min(xy+int2(x,y),size.xy-1)+.5)/size.xy,0));
    return z;
}
