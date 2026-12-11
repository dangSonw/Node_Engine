float3 bendPlant(float3 p, float3 origin, float2 wind) {
    float phase=wind.y+dot(origin.xz,float2(.37,.61))+.45*p.y;
    float height=max(p.y,0);
    float bend=wind.x*height*saturate(height*2);
    return p+float3(sin(phase),0,.35*cos(phase*.91))*bend;
}
