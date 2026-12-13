// Orthographic depth increases in the direction of the falling particles.
bool sheltered(float3 world, float4x4 projection, float bias) {
    float4 p = mul(projection, float4(world, 1));
    if (p.w == 0 || any(abs(p.xy) >= 1) || p.z <= 0 || p.z >= 1) return false;
    float2 uv = p.xy * float2(.5, -.5) + .5;
    return p.z - bias > shelterDepth.SampleLevel(shelterSampler, uv, 0);
}
