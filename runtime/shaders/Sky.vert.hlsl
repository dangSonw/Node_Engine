struct Output { float4 Position : SV_Position; float2 Ndc : TEXCOORD0; };
Output main(uint id : SV_VertexID) {
    Output v;
    v.Ndc = float2(id == 1 ? 3 : -1, id == 2 ? 3 : -1);
    v.Position = float4(v.Ndc, 1, 1);
    return v;
}
