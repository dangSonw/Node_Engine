// Keep the seed separate from position so large seeds preserve sub-cell detail.
float weatherHash(float2 cell, float seed) {
    float3 p = frac(float3(cell, seed) * float3(.1031, .1030, .0973));
    p += dot(p, p.yzx + 33.33);
    return frac((p.x + p.y) * p.z);
}

float weatherNoise(float2 position, float seed) {
    float2 cell = floor(position);
    float2 uv = frac(position);
    uv = uv * uv * (3 - 2 * uv);
    float a = lerp(weatherHash(cell, seed), weatherHash(cell + float2(1, 0), seed), uv.x);
    float b = lerp(weatherHash(cell + float2(0, 1), seed), weatherHash(cell + 1, seed), uv.x);
    return lerp(a, b, uv.y);
}

// Coverage uses the geometric normal, independent of normal-map detail.
float2 surfaceCoverage(float2 position, float3 normal, float4 weather, inout float3 albedo) {
    float up = normal.y * rsqrt(max(dot(normal, normal), 1e-8));
    if (up <= .06) return 0;
    float broad = weatherNoise(position * .72, weather.w);
    float2 detailUV = float2(position.x + position.y, position.y - position.x) * 3.2;
    float detail = weatherNoise(detailUV, weather.w + 1);
    float variation = lerp(broad, detail, .32);
    float snow = smoothstep(.28, .91, up) * saturate(weather.y + (variation - .5) * 2 * weather.y * (1 - weather.y));
    float wet = weather.x * smoothstep(.06, .82, up) * (.38 + .62 * smoothstep(.2, .8, variation)) * (1 - snow);
    albedo *= 1 - .35 * wet;
    albedo = lerp(albedo, float3(.80, .86, .93) * (.9 + .1 * detail), snow);
    return float2(wet, snow);
}

float3 rainNormal(float3 normal, float2 position, float time, float seed, float strength) {
    if (time < 0) return normal;
    // Evaluate derivatives before any per-pixel branches. Skip unresolved rings.
    float2 footprint = fwidth(position);
    strength *= 1 - smoothstep(.012, .065, max(footprint.x, footprint.y));
    if (strength <= 0) return normal;

    float2 grid = position * 1.8;
    float2 cell = floor(grid);
    float cycle = time * 1.65 + weatherHash(cell, seed);
    float age = frac(cycle);
    float eventSeed = seed + floor(cycle);
    float2 jitter = float2(weatherHash(cell, eventSeed + 11), weatherHash(cell, eventSeed + 23));
    float2 offset = frac(grid) - .5 - (jitter - .5) * .22;
    float radius = length(offset);

    // The expanding crest and trough stay within the cell even at maximum jitter.
    float phase = (radius - .30 * age) / .085;
    float envelope = saturate(1 - phase * phase);
    float slope = 3.5 * phase * envelope * envelope * smoothstep(0, .18, age) * (1 - age);
    float2 tilt = offset * (slope * strength / max(radius, .02));
    return normalize(normal - float3(tilt.x, 0, tilt.y));
}
