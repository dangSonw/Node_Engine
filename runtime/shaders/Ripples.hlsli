// Centimetre-scale wind ripples fade as the pixel footprint grows.
float3 rippleNormal(float3 normal,float2 p,float time,float amount) {
    float2 footprint=fwidth(p);
    float atten=amount/(1+12*dot(footprint,footprint));
    float warp=sin(dot(p,float2(.57,.31))+.4*time)+.55*sin(p.y*.9-.3*time);
    float2 slope=.056*float2(.24,.97)*cos(dot(p,float2(2.2,9.1))+time*2.1+warp)
                +.034*float2(-.43,.90)*cos(dot(p,float2(-5.4,13.2))-time*2.9+warp)
                +.018*float2(.68,.73)*cos(dot(p,float2(19.1,21.6))+time*3.6+warp*2);
    return normalize(normal-float3(slope.x,0,slope.y)*atten);
}
