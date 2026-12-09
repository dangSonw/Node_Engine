cbuffer Grid : register(b0, space1) {
    float4x4 viewProjection;
    float4 grid; // snapped origin XZ, cell spacing, cells either side
};
struct Output {
    float4 Position : SV_Position;
    float2 Offset : TEXCOORD0;
    nointerpolation float4 Color : TEXCOORD1;
};
Output main(uint vertex : SV_VertexID) {
    int lineIndex = int(vertex / 2);
    int width = int(grid.w) * 2 + 1;
    bool alongZ = lineIndex < width;
    float index = float((lineIndex % width) - int(grid.w));
    float end = (vertex % 2 == 0) ? -grid.w : grid.w;
    float2 offset = alongZ ? float2(index, end) : float2(end, index);
    float2 worldXZ = grid.xy + offset * grid.z;
    bool axis = abs(alongZ ? worldXZ.x : worldXZ.y) < grid.z * 0.005;
    bool major = abs(fmod(round((alongZ ? worldXZ.x : worldXZ.y) / grid.z), 5.0)) < 0.5;
    Output result;
    result.Position = mul(viewProjection, float4(worldXZ.x, 0.0001 * grid.z, worldXZ.y, 1));
    result.Offset = offset / grid.w;
    result.Color = axis ? (alongZ ? float4(.075,.21,.48,.72) : float4(.51,.105,.07,.72))
                        : float4(.22,.28,.32, major ? .54 : .26);
    return result;
}
