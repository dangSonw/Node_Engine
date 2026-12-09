struct Input {
    float2 Offset : TEXCOORD0;
    nointerpolation float4 Color : TEXCOORD1;
};
float4 main(Input input) : SV_Target0 {
    float fade = 1 - smoothstep(.55, 1, max(abs(input.Offset.x),abs(input.Offset.y)));
    return float4(input.Color.rgb, input.Color.a * fade);
}
