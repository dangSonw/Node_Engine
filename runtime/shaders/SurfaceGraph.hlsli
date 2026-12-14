[[vk::combinedImageSampler]] Texture2D<float4> SurfaceDetail : register(t5, space2);
[[vk::combinedImageSampler]] SamplerState SurfaceDetailSampler : register(s5, space2);
cbuffer SurfaceProgram : register(b1,space3) {
    int4 programHeader; // Op count, output register, weather zone count, level offset.
    float4 programData[96 + 8 + 3]; // Instructions, then XZ bounds and packed levels.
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
// Integer hashing keeps lattice values reproducible in the editor and on mobile.
float surfaceHash(int2 cell) {
    uint n=asuint(cell.x)*1597334677u+asuint(cell.y)*3812015801u;
    n=(n^(n>>16))*2246822519u;
    return float((n^(n>>13))&65535u)/65535.;
}
float surfaceNoise(float2 p) {
    p=clamp(p,-1e7,1e7);
    int2 cell=int2(floor(p));
    float2 t=smoothstep(0,1,frac(p));
    float a=lerp(surfaceHash(cell),surfaceHash(cell+int2(1,0)),t.x);
    float b=lerp(surfaceHash(cell+int2(0,1)),surfaceHash(cell+int2(1,1)),t.x);
    return lerp(a,b,t.y);
}
float4 surfaceColor(float4 source, float2 uv, float3 normal, float3 world) {
    float3 r[48];
    float2 span=max(uvBounds.zw-uvBounds.xy,1e-6);
    float2 localUV=parameters.w!=0 ? saturate((uv-uvBounds.xy)/span) : uv;
    float2 uvDx=ddx(uv),uvDy=ddy(uv);
    [loop] for(int i=0;i<programHeader.x;++i) {
        int4 op=(int4)programData[i*2];
        float3 value=programData[i*2+1].rgb;
        switch(op.x) {
        case 0: r[i]=value; break;
        case 1: r[i]=float3(uv,0); break;
        case 2: r[i]=normalize(normal)*.5+.5; break;
        case 3: r[i]=source.rgb; break;
        case 4: r[i]=r[op.y]+r[op.z]; break;
        case 5: r[i]=r[op.y]*r[op.z]; break;
        case 6: r[i]=lerp(r[op.y],r[op.z],saturate(value.x)); break;
        case 7: {float2 cell=floor(r[op.y].xy*value.x); r[i]=frac((cell.x+cell.y)*.5)*2; break;}
        case 8: r[i]=.5+.5*sin(r[op.y]*value.x); break;
        case 9: r[i]=spritePhase.z*value; break;
        case 10: r[i]=r[op.y]+spritePhase.z*value; break;
        case 11: r[i]=surfaceNoise(r[op.y].xy*value.xy+value.z); break;
        case 12: r[i]=r[op.y]+(r[op.z]-.5)*value; break;
        case 13: {
            float2 coords=r[op.y].xy;
            if(parameters.w!=0) coords=uvBounds.xy+saturate(coords)*span;
            r[i]=BaseColor.SampleGrad(TextureSampler,coords,uvDx,uvDy).rgb;
            break;
        }
        case 14: r[i]=SurfaceDetail.SampleGrad(SurfaceDetailSampler,r[op.y].xy,uvDx,uvDy).rgb; break;
        case 15: r[i]=smoothstep(value.x,value.y,r[op.y]); break;
        case 16: r[i]=lerp(r[op.y],r[op.z],saturate(r[op.w].x)); break;
        case 17: {
            float3 view=normalize(cameraPosition.xyz-world);
            float rim=1-saturate(abs(dot(view,normalize(normal))));
            r[i]=pow(rim,max(.001,value.x));
            break;
        }
        case 18: r[i]=saturate(r[op.y]); break;
        case 19: r[i]=r[op.y]-r[op.z]; break;
        case 20: r[i]=1-r[op.y]; break;
        case 21: r[i]=world; break;
        case 22: r[i]=dot(r[op.y],value); break;
        case 23: r[i]=r[op.y]*value; break;
        case 24: r[i]=frac(r[op.y]); break;
        default: r[i]=float3(localUV,0); break;
        }
    }
    if(spritePhase.w>0) source.a*=saturate(r[int(spritePhase.w)-1].x);
    return float4(r[programHeader.y],source.a);
}
