[[vk::binding(0,0)]] RaytracingAccelerationStructure world;
[[vk::binding(1,0)]] RWStructuredBuffer<uint4> result;
struct Parameters {float4 origin;float4 direction;};
[[vk::push_constant]] Parameters ray;
[numthreads(1,1,1)] void main(){
    RayDesc desc;desc.Origin=ray.origin.xyz;desc.Direction=ray.direction.xyz;desc.TMin=0;desc.TMax=1e20;
    RayQuery<RAY_FLAG_FORCE_OPAQUE> q;
    q.TraceRayInline(world,0,255,desc);
    while(q.Proceed()){}
    if(q.CommittedStatus()==COMMITTED_TRIANGLE_HIT)
        result[0]=uint4(1,q.CommittedInstanceID(),q.CommittedPrimitiveIndex(),asuint(q.CommittedRayT()));
    else result[0]=0;
}
