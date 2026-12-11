float3 airGradient(float3 ray,float3 horizon,float3 zenith) {
    return lerp(horizon,zenith,1-exp(-3.3*max(ray.y,0)));
}
float3 airFog(float3 rgb,float3 pos,float3 eye,float4 horizon) {
    float distanceToEye=length(pos-eye);
    float nearGround=.46+.54*exp(-.09*max(0,(pos.y+eye.y)*.5));
    return lerp(horizon.rgb,rgb,exp(-distanceToEye*horizon.w*nearGround));
}
