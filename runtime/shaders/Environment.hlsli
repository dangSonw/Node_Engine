float2 EnvironmentUV(float3 direction, float layer, float inverseLayerHeight) {
    float2 uv = float2(frac(atan2(direction.z, direction.x) / 6.283185307 + .5),
                       acos(clamp(direction.y, -1, 1)) / 3.141592654);
    uv.y = (layer + clamp(uv.y, .5 * inverseLayerHeight, 1 - .5 * inverseLayerHeight)) / 7;
    return uv;
}
