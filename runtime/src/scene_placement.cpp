#define GLM_ENABLE_EXPERIMENTAL
#include "display.hpp"
#include <glm/gtx/euler_angles.hpp>
#include <glm/gtx/quaternion.hpp>

namespace rt {
namespace {
// Ray parameters remain in world units after transforming into mesh coordinates.
bool overlaps_bounds(const GpuMesh& mesh,Vec3 origin,Vec3 ray,double limit) {
    double enter=0;
    for(int axis=0;axis<3;++axis) {
        if(std::abs(ray[axis])<1e-15) {
            if(origin[axis]<mesh.minimum[axis] || origin[axis]>mesh.maximum[axis]) return false;
        } else {
            double a=(mesh.minimum[axis]-origin[axis])/ray[axis];
            double b=(mesh.maximum[axis]-origin[axis])/ray[axis];
            enter=std::max(enter,std::min(a,b));
            limit=std::min(limit,std::max(a,b));
            if(limit<enter) return false;
        }
    }
    return true;
}

bool belongs_to(Ctx& ctx,EntityRef part,const std::string& root) {
    if(root.empty() || !EntityExists(ctx,part)) return false;
    for(;!part.id.empty();part=GetParent(ctx,part))
        if(part.id==root) return true;
    return false;
}
}

std::pair<Vec3,Vec3> Display::screen_ray(double x,double y) const {
    auto unproject=[&](double z) {
        const auto p=glm::dmat4(inverse_view_projection)*glm::dvec4(2*x-1,1-2*y,z,1);
        return Vec3(p)/p.w;
    };
    const auto start=unproject(0);
    return {start,glm::normalize(unproject(1)-start)};
}

std::optional<Display::Hit> Display::intersect(Ctx& ctx,Vec3 start,Vec3 direction,const std::string& exclude) const {
    if(!ray_query) {
        const auto props=SDL_GetGPUDeviceProperties(gpu);
        ray_query=std::make_unique<VulkanRayQuery>(SDL_GetStringProperty(props,SDL_PROP_GPU_DEVICE_NAME_STRING,""));
    }
    auto entities=RenderEntities(ctx);
    if(!isolated.empty())
        std::erase_if(entities,[&](const auto& e){return !isolated.contains(e.id);});
    if(ray_query->available()) {
        std::vector<RayInstance> instances;
        for(const auto& e:entities) {
            const auto& mesh=*meshes.at(e.mesh);
            if(!mesh.pick_indices.empty() && !belongs_to(ctx,{e.id},exclude) && std::abs(glm::determinant(e.matrix))>=1e-15)
                instances.push_back({e.id,&mesh,e.matrix});
        }
        auto hit=ray_query->trace(instances,start,direction);
        if(ray_query->available()) {
            if(!hit) return {};
            const auto& instance=instances.at(hit->instance);
            auto& mesh=*instance.mesh;
            size_t index=size_t(hit->triangle)*3;
            Vec3 a=mesh.pick_positions.at(mesh.pick_indices.at(index));
            Vec3 ab=Vec3(mesh.pick_positions.at(mesh.pick_indices.at(index+1)))-a;
            Vec3 ac=Vec3(mesh.pick_positions.at(mesh.pick_indices.at(index+2)))-a;
            Vec3 normal=glm::normalize(glm::transpose(glm::inverse(glm::dmat3(instance.world)))*glm::cross(ab,ac));
            if(glm::dot(normal,direction)>0) normal=-normal;
            return Hit{instance.id,start+direction*double(hit->distance),normal};
        }
    }
    double nearest=std::numeric_limits<double>::infinity();
    std::optional<Hit> hit;
    for(const auto& instance:entities) {
        if(belongs_to(ctx,{instance.id},exclude)) continue;
        const glm::dmat4 matrix(instance.matrix);
        if(std::abs(glm::determinant(matrix))<1e-15) continue;
        const auto inverse=glm::inverse(matrix);
        const Vec3 origin(inverse*glm::dvec4(start,1)), ray(glm::dmat3(inverse)*direction);
        const auto& mesh=*meshes.at(instance.mesh);
        if(!overlaps_bounds(mesh,origin,ray,nearest)) continue;
        for(size_t i=0;i+2<mesh.pick_indices.size();i+=3) {
            const Vec3 a(mesh.pick_positions[mesh.pick_indices[i]]);
            const Vec3 ab=Vec3(mesh.pick_positions[mesh.pick_indices[i+1]])-a;
            const Vec3 ac=Vec3(mesh.pick_positions[mesh.pick_indices[i+2]])-a;
            const Vec3 p=glm::cross(ray,ac);
            const double det=glm::dot(ab,p);
            if(std::abs(det)<1e-12*glm::length(ab)*glm::length(p) || det==0) continue;
            const Vec3 delta=origin-a, q=glm::cross(delta,ab);
            const double u=glm::dot(delta,p)/det, v=glm::dot(ray,q)/det;
            if(u<0 || v<0 || u+v>1) continue;
            const double distance=glm::dot(ac,q)/det;
            if(distance<0 || distance>=nearest) continue;
            Vec3 normal=glm::normalize(glm::transpose(glm::dmat3(inverse))*glm::cross(ab,ac));
            if(glm::dot(normal,direction)>0) normal=-normal;
            nearest=distance;
            hit=Hit{instance.id,start+direction*distance,normal};
        }
    }
    return hit;
}

Vec3 Display::orbit_back() const {
    if(flat_view) return {0,0,1};
    const auto y=glm::radians(yaw), p=glm::radians(pitch);
    return {std::sin(y)*std::cos(p),std::sin(p),std::cos(y)*std::cos(p)};
}

Vec3 Display::navigation_anchor(Ctx& ctx,double x,double y) const {
    const Vec3 back=orbit_back(), right=glm::normalize(glm::cross(Vec3(0,1,0),back));
    const Vec3 up=glm::cross(back,right);
    const double half=distance*std::tan(glm::radians(22.5));
    const Vec3 offset=half*((2*x-1)*width/std::max(1u,height)*right+(1-2*y)*up);
    const Vec3 eye=target+back*distance;
    const Vec3 start=flat_view?eye+offset+back*(distance*30+100):eye;
    const Vec3 ray=flat_view?-back:glm::normalize(offset-back*distance);
    if(auto hit=intersect(ctx,start,ray)) return hit->point;
    return target+offset;
}

void Display::pan(double dx,double dy,double depth) {
    const Vec3 back=orbit_back(), right=glm::normalize(glm::cross(Vec3(0,1,0),back));
    const double span=2*std::tan(glm::radians(22.5))*(flat_view?distance:depth);
    target+=span*(-dx*width/std::max(1u,height)*right+dy*glm::cross(back,right));
    auto_frame=false;
}

void Display::zoom(Ctx& ctx,double x,double y,double steps,bool anchor) {
    const double next=std::clamp(distance*std::pow(.9,steps),.1,1.e6);
    if(anchor) {
        Vec3 shift=navigation_anchor(ctx,x,y)-target;
        if(flat_view) shift.z=0;
        target+=shift*(1-next/distance);
    }
    distance=next;
    auto_frame=false;
}

Json Display::placement(Ctx& ctx,EntityRef entity,bool align,std::optional<glm::dvec2> screen) const {
    const auto old_world=GetWorldMatrix(ctx,entity);
    Vec3 start(old_world[3]), ray(0,-1,0);
    if(screen) {
        if(!pick_camera_valid) throw std::runtime_error("Scene camera is not ready");
        std::tie(start,ray)=screen_ray(screen->x,screen->y);
    }
    auto hit=intersect(ctx,start,ray,entity.id);
    if(!hit && !screen) hit=Hit{"",{start.x,0,start.z},{0,1,0}};
    if(!hit) return {{"event","placement_missed"},{"entity",entity.id}};
    const auto parent=GetParent(ctx,entity);
    const glm::dmat4 parent_world=parent.id.empty()?glm::dmat4(1):GetWorldMatrix(ctx,parent);
    if(std::abs(glm::determinant(old_world))<1e-15)
        throw std::runtime_error("Placement requires nonzero scale on the entity and its parents");
    const auto inverse_parent=glm::inverse(parent_world);
    Vec3 angles=GetRotation(ctx,entity);
    const Vec3 scale=GetScale(ctx,entity);
    auto rotation=glm::eulerAngleYXZ(glm::radians(angles.y),glm::radians(angles.x),glm::radians(angles.z));
    if(align) {
        const Vec3 up=glm::normalize(Vec3(rotation[1]))*(scale.y<0?-1.:1.);
        const Vec3 desired=glm::normalize(glm::dmat3(inverse_parent)*hit->normal);
        rotation=glm::mat4_cast(glm::rotation(up,desired))*rotation;
        double yaw,pitch,roll;
        glm::extractEulerAngleYXZ(rotation,yaw,pitch,roll);
        angles=glm::degrees(Vec3(pitch,yaw,roll));
    }
    // Find the lowest projected vertex of the whole selection, including children.
    const auto linear=glm::dmat3(parent_world*glm::scale(rotation,scale));
    const auto from_world=glm::inverse(old_world);
    double support=std::numeric_limits<double>::infinity();
    for(const auto& part:RenderEntities(ctx)) {
        if(!belongs_to(ctx,{part.id},entity.id)) continue;
        const auto local=from_world*GetWorldMatrix(ctx,{part.id});
        const Vec3 axis=glm::transpose(glm::dmat3(local))*glm::transpose(linear)*hit->normal;
        const double offset=glm::dot(linear*Vec3(local[3]),hit->normal);
        for(const auto& vertex:meshes.at(part.mesh)->pick_positions)
            support=std::min(support,glm::dot(axis,Vec3(vertex))+offset);
    }
    const Vec3 pivot=hit->point-hit->normal*(std::isfinite(support)?support:0.);
    const Vec3 position(inverse_parent*glm::dvec4(pivot,1));
    return {{"event","placement_ready"},{"entity",entity.id},{"surface",hit->id},
            {"position",vec_json(position)},{"rotation",vec_json(angles)},{"normal",vec_json(hit->normal)}};
}
}
