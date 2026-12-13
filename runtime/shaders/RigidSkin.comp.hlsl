// One thread per triangle, so all three vertices share the exact face normal.
ByteAddressBuffer vertices : register(t0, space0);
RWByteAddressBuffer outputVertices : register(u0, space1);
cbuffer Palette : register(b0, space2) {
    uint4 header;
#ifndef STORAGE_SKIN
    // Three float4 rows per joint, including translation.
    row_major float3x4 transforms[85];
#endif
};

#ifdef STORAGE_SKIN
StructuredBuffer<float4> rows : register(t1, space0);
float3x4 transform(uint index) {
    uint start = index * 3;
    return float3x4(rows[start], rows[start + 1], rows[start + 2]);
}
#else
float3x4 transform(uint index) { return transforms[index]; }
#endif

float3 position(uint index, uint baseJoint) {
    uint4 binding = vertices.Load4(index * 40);
    float3 localPosition = asfloat(binding.xyz);
#ifdef WEIGHTED_SKIN
    // Multi-joint bindings point into (palette index, float weight) pairs
    // following the mesh vertices. Keep the authored accumulation order.
    uint count = binding.w >> 24;
    if (count != 0) {
        uint offset = header.z + (binding.w & 0x00ffffff) * 8;
        precise float3 total = 0;
        precise float sum = 0;
        for (uint i = 0; i < count; ++i) {
            uint2 influence = vertices.Load2(offset + i * 8);
            float weight = asfloat(influence.y);
            total += weight * mul(transform(baseJoint + influence.x), float4(localPosition, 1));
            sum += weight;
        }
        return total / sum;
    }
#endif
    precise float3 transformed = mul(transform(baseJoint + binding.w), float4(localPosition, 1));
    return transformed;
}

void writeVertex(uint index, uint baseVertex, float3 p, float3 normal, float shade) {
    uint offset = (baseVertex + index) * 52;
    outputVertices.Store3(offset, asuint(p));
    outputVertices.Store4(offset + 12, vertices.Load4(index * 40 + 16));
    outputVertices.Store2(offset + 28, vertices.Load2(index * 40 + 32));
    outputVertices.Store4(offset + 36, asuint(float4(shade, normal)));
}

[numthreads(64, 1, 1)]
void main(uint3 thread : SV_DispatchThreadID) {
    if (thread.x >= header.x) return;
    uint first = thread.x * 3;
    uint baseJoint = thread.y * header.y;
    uint baseVertex = thread.y * header.x * 3;
    float3 a = position(first, baseJoint);
    float3 b = position(first + 1, baseJoint);
    float3 c = position(first + 2, baseJoint);
    precise float3 face = cross(b - a, c - a);
    float3 normal = length(face) > 0 ? normalize(face) : float3(0, 0, 1);
    float shade = 0.35 + 0.65 * max(0.0, dot(normal, normalize(float3(0.3, 0.8, 0.5))));
    writeVertex(first, baseVertex, a, normal, shade);
    writeVertex(first + 1, baseVertex, b, normal, shade);
    writeVertex(first + 2, baseVertex, c, normal, shade);
}
