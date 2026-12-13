#ifndef WATER_SPACE
#define WATER_SPACE space1
#endif
cbuffer Water : register(b1,WATER_SPACE) {
    // These 16x16 samples fill SDL Vulkan's 4096-byte uniform section.
    float4 displacement[256];
};
float4 waterSample(float2 p,float period) {
    float2 index=frac(p/period)*16;
    int2 cell=(int2)index;
    int2 next=(cell+1)%16;
    return lerp(lerp(displacement[cell.y*16+cell.x],displacement[cell.y*16+next.x],frac(index.x)),
                lerp(displacement[next.y*16+cell.x],displacement[next.y*16+next.x],frac(index.x)),frac(index.y));
}
float3 waterNormal(float2 p,float period) {
    float h=period/32;
    float3 dx=float3(2*h,0,0)+waterSample(p+float2(h,0),period).xyz-waterSample(p-float2(h,0),period).xyz;
    float3 dz=float3(0,0,2*h)+waterSample(p+float2(0,h),period).xyz-waterSample(p-float2(0,h),period).xyz;
    return cross(dz,dx);
}
