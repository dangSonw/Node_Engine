#ifndef WATER_SPACE
#define WATER_SPACE space1
#endif
cbuffer Water : register(b1,WATER_SPACE) {
    float4 waterPeriod;
    float4 displacement[256];
};
float4 waterSample(float2 p) {
    float2 index=frac(p/waterPeriod.x)*16;
    int2 cell=(int2)index;
    int2 next=(cell+1)%16;
    return lerp(lerp(displacement[cell.y*16+cell.x],displacement[cell.y*16+next.x],frac(index.x)),
                lerp(displacement[next.y*16+cell.x],displacement[next.y*16+next.x],frac(index.x)),frac(index.y));
}
