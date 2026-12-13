// A periodic field in world space. Only the wrap boundary follows the camera.
cbuffer Precipitation : register(b0,space1) {
    float4x4 vp;
    float4 right,up,eye;
    float4 field;  // Game time, seed, wind XZ
    float4 motion; // Fall speed, radius, particle type, integrated gust
    float4 tint;
};
struct Out {
    float4 position : SV_Position;
    float4 color : TEXCOORD0;
    float2 uv : TEXCOORD1;
    float3 world : TEXCOORD2;
    float2 style : TEXCOORD3;
};
float random01(uint n) {
    n^=n>>16; n*=0x7feb352du; n^=n>>15; n*=0x846ca68bu; n^=n>>16;
    return float(n>>8)/16777216.0;
}
Out main(uint id:SV_VertexID,uint instance:SV_InstanceID) {
    float2 corners[6]={float2(-1,-1),float2(-1,1),float2(1,1),float2(-1,-1),float2(1,1),float2(1,-1)};
    float2 uv=corners[id];
    uint key=instance*5u+uint(field.y)*1664525u;
    float3 initial=float3(random01(key),random01(key+1),random01(key+2));
    float scale=.62+.76*random01(key+3);
    float time=field.x;
    float2 wind=field.zw*(.85+.30*random01(key+4));
    float3 velocity=float3(wind.x,-motion.x*scale,wind.y);
    float3 drift=velocity*time;
    drift.xz+=wind*motion.w;
    bool streak=motion.z<.5;
    if(!streak) {
        float phase=initial.y*6.283185+time*scale;
        drift+=float3(.45*sin(phase),.21*sin(phase*1.3),.28*cos(phase*1.7));
    }
    float3 extent=float3(26,18,26);
    float3 relative=(frac(initial+(drift-eye.xyz)/extent+.5)-.5)*extent;
    float3 center=eye.xyz+relative;
    float3 edge=abs(relative)/extent;
    float distanceToEye=length(relative);
    float fade=(1-smoothstep(.38,.5,max(edge.x,max(edge.y,edge.z))))*smoothstep(.55,1.8,distanceToEye);
    float radius=motion.y*scale;
    float3 vertex=center;
    if(streak) {
        float3 side=cross(velocity,relative);
        side=dot(side,side)>1e-6?normalize(side):right.xyz;
        vertex+=side*radius*uv.y+velocity*uv.x*.0065;
    } else {
        vertex+=radius*(right.xyz*uv.x+up.xyz*uv.y);
    }
    Out o;
    o.position=mul(vp,float4(vertex,1));
    o.color=float4(tint.rgb,tint.a*fade*min(1,scale));
    o.uv=uv;
    o.world=vertex;
    o.style=float2(streak?2:0,streak?.08:.24);
    return o;
}
