struct Quad{float4 a,b,color,style;};
cbuffer Batch:register(b0,space1){float4x4 vp;float4 right,up,eye;Quad quads[48];};
struct Out{float4 position:SV_Position;float4 color:TEXCOORD0;float2 uv:TEXCOORD1;float3 world:TEXCOORD2;float2 style:TEXCOORD3;};
Out main(uint id:SV_VertexID,uint instance:SV_InstanceID){
    float2 corners[6]={float2(-1,-1),float2(-1,1),float2(1,1),float2(-1,-1),float2(1,1),float2(1,-1)};
    float2 uv=corners[id];Quad q=quads[instance];Out o;
    float3 p=q.a.xyz;
    if(q.style.x>0){
        float3 seg=q.b.xyz-q.a.xyz;
        float3 side=cross(seg,eye.xyz-p);side=dot(side,side)>.000001?normalize(side):right.xyz;
        p=lerp(p,q.b.xyz,uv.x*.5+.5)+side*uv.y*q.a.w;
    }else p+=(right.xyz*uv.x+up.xyz*uv.y)*q.a.w;
    // Atlas coordinates start at the top left. The supplied UV rectangle
    // already ends at texel centers to avoid bleeding between frames.
    if(q.style.x<0) uv=q.b.xy+q.b.zw*(uv*float2(.5,-.5)+.5);
    o.position=mul(vp,float4(p,1));o.color=q.color;o.uv=uv;o.world=p;o.style=q.style.xy;return o;
}
