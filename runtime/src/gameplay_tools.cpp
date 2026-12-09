#include "runtime.hpp"
#include <glm/gtc/constants.hpp>

namespace rt {
namespace {
void require(bool valid,const char* message) {
    if(!valid) throw std::runtime_error(message);
}
}
Vec3 WorldToParentPosition(Ctx& c,EntityRef id,Vec3 world) {
    const auto parent=GetParent(c,id);
    if(parent.id.empty()) return finite(world);
    const auto model=GetWorldMatrix(c,parent);
    require(std::abs(glm::determinant(model))>1e-12,"Parent transform is singular");
    return finite(Vec3(glm::inverse(model)*glm::dvec4(world,1)));
}
namespace {
Vec3 safe_eye(Ctx& c,EntityRef target,Vec3 start,Vec3 end,double radius) {
    const auto delta=end-start;
    const double distance=glm::length(delta);
    if(!c.physics || distance<1e-8) return end;
    const auto hit=PhysicsSphereCast(c,start,radius,delta,4294967295LL,false,target);
    return std::get<0>(hit)?start+delta*std::max(0.,std::get<4>(hit)-.001/distance):end;
}
void camera_rig(Ctx& c,EntityRef camera,EntityRef target,Vec3 offset,double yaw,double pitch,
                double distance,double rate,double radius,bool target_heading) {
    require(HasCamera(c,camera) && camera!=target,"Rig requires a camera and a distinct target");
    require(finite(rate)>=0 && finite(distance)>=0 && finite(radius)>=.001 && radius<=100000,
            "Rig distance and damping must be nonnegative; choose a positive collision radius");
    pitch=glm::radians(std::clamp(finite(pitch),-89.,89.));
    yaw=glm::radians(finite(yaw));
    const auto target_matrix=GetWorldMatrix(c,target);
    if(target_heading) {
        const Vec3 facing=-Vec3(target_matrix[2]);
        if(std::hypot(facing.x,facing.z)>1e-8) yaw+=std::atan2(-facing.x,-facing.z);
    }
    Vec3 forward{-std::sin(yaw)*std::cos(pitch),std::sin(pitch),-std::cos(yaw)*std::cos(pitch)};
    Vec3 base(target_matrix[3]);
    const auto pivot=safe_eye(c,target,base,base+finite(offset),radius);
    const auto desired=safe_eye(c,target,pivot,pivot-forward*distance,radius);
    const auto current=GetWorldPosition(c,camera);
    const auto alpha=rate==0?1.:-std::expm1(-rate*std::max(0.,c.dt));
    const auto position=safe_eye(c,target,pivot,glm::mix(current,desired,alpha),radius);
    SetPosition(c,camera,WorldToParentPosition(c,camera,position));
    Vec3 aim=distance>0?pivot-position:forward;
    if(glm::length(aim)<1e-8) aim=forward;
    const Vec3 up=std::abs(glm::normalize(aim).y)>.999999?Vec3(0,0,1):Vec3(0,1,0);
    CameraLookAt(c,camera,position+aim,up);
}
std::string key(const std::string& prefix,const std::string& name) {
    require(!name.empty() && name.size()<=96,"A 1–96 byte name is required");
    auto result=prefix+name;
    VariableName(result);
    return result;
}
const Value* saved(Ctx& c,EntityRef owner,const std::string& name) {
    require(EntityExists(c,owner),"Gameplay state owner does not exist");
    const auto store=c.entity_variables.find(owner.id);
    if(store==c.entity_variables.end()) return nullptr;
    const auto field=store->second.find(name);
    return field==store->second.end()?nullptr:&field->second;
}
}

void FirstPersonRig(Ctx& c,EntityRef camera,EntityRef target,Vec3 offset,double yaw,double pitch,double rate,double radius) {
    camera_rig(c,camera,target,offset,yaw,pitch,0,rate,radius,true);
}
void ThirdPersonRig(Ctx& c,EntityRef camera,EntityRef target,Vec3 offset,double yaw,double pitch,double distance,double rate,double radius) {
    camera_rig(c,camera,target,offset,yaw,pitch,distance,rate,radius,true);
}
void OrbitCameraRig(Ctx& c,EntityRef camera,EntityRef target,Vec3 offset,double yaw,double pitch,double distance,double rate,double radius) {
    camera_rig(c,camera,target,offset,yaw,pitch,distance,rate,radius,false);
}
EntityRef NearestInteractable(Ctx& c,EntityRef actor,std::string tag,double range,bool line_of_sight) {
    require(finite(range)>=0,"Interaction range must be nonnegative");
    const auto start=GetWorldPosition(c,actor);
    EntityRef nearest;
    for(const auto& id:FindEntitiesByTag(c,tag)) {
        if(id==actor || !IsEntityActive(c,id)) continue;
        const auto delta=GetWorldPosition(c,id)-start;
        const double distance=glm::length(delta);
        if(distance>range || (distance==range && !nearest.id.empty())) continue;
        if(line_of_sight && c.physics && distance>1e-8) {
            const auto hit=PhysicsRaycastHit(c,start,delta,4294967295LL,false,actor);
            if(std::get<0>(hit) && std::get<1>(hit)!=id) continue;
        }
        nearest=id; range=distance;
    }
    return nearest;
}
Array<EntityRef> SensorOccupants(Ctx& c,EntityRef sensor,double radius,std::string tag,std::int64_t mask) {
    auto hits=PhysicsOverlapSphere(c,GetWorldPosition(c,sensor),radius,mask,true,sensor);
    if(!tag.empty()) std::erase_if(hits,[&](const auto& id){return !HasEntityTag(c,id,tag);});
    return hits;
}
bool CollectPickup(Ctx& c,EntityRef actor,EntityRef pickup,std::string item,std::int64_t count,double range) {
    require(finite(range)>=0 && actor!=pickup,"Choose a distinct pickup and a nonnegative range");
    if(!IsEntityActive(c,actor) || !IsEntityActive(c,pickup) ||
       glm::distance(GetWorldPosition(c,actor),GetWorldPosition(c,pickup))>range) return false;
    if(!InventoryAddItem(c,actor,item,count)) return false;
    SetEntityActive(c,pickup,false);
    return true;
}
void SetDoorOpen(Ctx& c,EntityRef door,Vec3 closed,double angle,bool open) {
    closed=finite(closed); angle=finite(angle);
    if(open) closed.y+=angle;
    SetRotation(c,door,finite(closed));
}
bool TryCooldown(Ctx& c,EntityRef actor,std::string name,double seconds) {
    name=key("cooldown/",name);
    require(finite(seconds)>=0,"Cooldown must be nonnegative");
    if(TimerExists(c,name,actor)) return false;
    if(seconds>0) StartTimer(c,name,seconds,false,actor);
    return true;
}
EntityRef AcquirePooledPrefab(Ctx& c,std::string pool,std::string prefab,Vec3 position,std::int64_t capacity) {
    const auto tag=key("pool/",pool);
    require(capacity>0 && capacity<=4096,"Pool capacity must be 1–4096");
    position=finite(position);
    std::int64_t count=0;
    for(const auto& id:FindEntitiesByTag(c,tag)) {
        if(GetPrefabAsset(c,id)!=prefab || GetPrefabRoot(c,id)!=id) continue;
        ++count;
        if(!GetEntityActiveSelf(c,id)) {
            SetPosition(c,id,WorldToParentPosition(c,id,position));
            SetEntityActive(c,id,true);
            return id;
        }
    }
    if(count>=capacity) return {};
    auto id=InstantiatePrefab(c,prefab,{},position);
    AddEntityTag(c,id,tag);
    return id;
}
void ReleasePooledPrefab(Ctx& c,EntityRef id,std::string pool) {
    require(HasEntityTag(c,id,key("pool/",pool)) && GetPrefabRoot(c,id)==id,"Entity does not belong to this prefab pool");
    SetEntityActive(c,id,false);
}
void MarkCheckpoint(Ctx& c,EntityRef actor,EntityRef marker) {
    SetScopedVariableValue(c,"entity","checkpoint/world_position",Value{GetWorldPosition(c,marker)},actor);
}
bool ReturnToCheckpoint(Ctx& c,EntityRef actor) {
    const auto* value=saved(c,actor,"checkpoint/world_position");
    if(!value) return false;
    const auto position=WorldToParentPosition(c,actor,std::get<Vec3>(*value));
    SetPosition(c,actor,position);
    if(HasBody(c,actor) && GetBodyType(c,actor)=="dynamic") {
        SetBodyVelocity(c,actor,Vec3(0));
        SetBodyAngularVelocity(c,actor,Vec3(0));
    }
    return true;
}

void PlayMotionTimeline(Ctx& c,EntityRef actor,std::string name,double duration,bool loop) {
    name=key("timeline/",name);
    require(finite(duration)>0,"Timeline duration must be positive");
    const auto* old=saved(c,actor,name);
    const std::optional<Value> previous=old?std::optional<Value>(*old):std::nullopt;
    SetScopedVariableValue(c,"entity",name,Value{Vec2(duration,-1)},actor);
    try { StartTimer(c,name,duration,loop,actor); }
    catch(...) {
        if(previous) c.entity_variables[actor.id][name]=*previous;
        else c.entity_variables[actor.id].erase(name);
        throw;
    }
}
double MotionProgress(Ctx& c,EntityRef actor,std::string name) {
    name=key("timeline/",name);
    const auto* value=saved(c,actor,name);
    if(!value) return 0;
    const auto state=std::get<Vec2>(*value);
    if(state.y>=0) return state.y;
    return std::clamp(1.-TimerRemaining(c,name,actor)/state.x,0.,1.);
}
void CancelMotionTimeline(Ctx& c,EntityRef actor,std::string name) {
    const double progress=MotionProgress(c,actor,name);
    name=key("timeline/",name);
    if(!saved(c,actor,name)) return;
    SetScopedVariableValue(c,"entity",name,Value{Vec2(0,progress)},actor);
    StopTimer(c,name,actor);
}
Vec3 MotionSpline(Array<Vec3> points,double progress) {
    require(points.size()>=2 && points.size()<=4096,"Choose 2–4096 spline control points");
    const double u=std::clamp(finite(progress),0.,1.)*double(points.size()-1);
    auto i=std::min(std::size_t(u),points.size()-2);
    double t=u-double(i);
    auto a=finite(points[i?i-1:0]),b=finite(points[i]),d=finite(points[std::min(i+2,points.size()-1)]);
    auto end=finite(points[i+1]);
    return finite(.5*(2.*b+(-a+end)*t+(2.*a-5.*b+4.*end-d)*t*t+(-a+3.*b-3.*end+d)*t*t*t));
}
void TweenTransform(Ctx& c,EntityRef id,Vec3 p0,Vec3 p1,Vec3 r0,Vec3 r1,Vec3 s0,Vec3 s1,double progress) {
    const double t=std::clamp(finite(progress),0.,1.);
    const double smooth=t*t*(3.-2.*t);
    auto position=finite(glm::mix(finite(p0),finite(p1),smooth));
    auto delta=glm::mod(finite(r1)-finite(r0)+180.,360.)-180.;
    auto rotation=finite(r0+delta*smooth), scale=finite(glm::mix(finite(s0),finite(s1),smooth));
    SetPosition(c,id,position); SetRotation(c,id,rotation); SetScale(c,id,scale);
}
void FollowMotionSpline(Ctx& c,EntityRef id,Array<Vec3> points,double progress) {
    SetPosition(c,id,WorldToParentPosition(c,id,MotionSpline(std::move(points),progress)));
}
void DriveMovingPlatform(Ctx& c,EntityRef id,Array<Vec3> points,double progress,Vec3 rotation,double seconds) {
    MoveKinematicBody(c,id,MotionSpline(std::move(points),progress),rotation,seconds);
}
}
