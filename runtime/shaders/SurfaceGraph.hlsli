cbuffer SurfaceProgram : register(b1,space3) {
    int4 programHeader; // Op count, output register, weather zone count, level offset.
    float4 programData[48 + 8 + 3]; // Instructions, then XZ bounds and packed levels.
};
float surfaceLevelAt(float2 position) {
    int slot=0; // The background level precedes all zone levels.
    [loop] for(int i=0;i<programHeader.z;++i) {
        float4 bounds=programData[2*programHeader.x+i];
        if(all(position>=bounds.xy) && all(position<bounds.zw)) {
            slot=i+1;
            break;
        }
    }
    return programData[programHeader.w+slot/4][slot%4];
}
float3 surfaceColor(float3 source, float2 uv, float3 normal) {
    if(programHeader.x==0) return source;
    float3 r[24];
    [loop] for(int i=0;i<programHeader.x;++i) {
        int3 op=(int3)programData[i*2].xyz;
        float3 value=programData[i*2+1].rgb;
        switch(op.x) {
        case 0: r[i]=value; break;
        case 1: r[i]=float3(uv,0); break;
        case 2: r[i]=normalize(normal)*.5+.5; break;
        case 3: r[i]=source; break;
        case 4: r[i]=r[op.y]+r[op.z]; break;
        case 5: r[i]=r[op.y]*r[op.z]; break;
        case 6: r[i]=lerp(r[op.y],r[op.z],saturate(value.x)); break;
        case 7: {float2 cell=floor(r[op.y].xy*value.x); r[i]=frac((cell.x+cell.y)*.5)*2; break;}
        default: r[i]=.5+.5*sin(r[op.y]*value.x); break;
        }
    }
    return r[programHeader.y];
}
