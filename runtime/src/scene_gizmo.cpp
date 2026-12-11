#define GLM_ENABLE_EXPERIMENTAL
#include "scene_gizmo.hpp"
#include "runtime.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <glm/gtx/euler_angles.hpp>
#include <imgui.h>
#include <ImGuizmo.h>

namespace rt {
SceneGizmo::SceneGizmo(SDL_GPUDevice* device,SDL_Window* window):ImGuiLayer(device,window) {
    ImGuizmo::SetImGuiContext(imgui);
}
void SceneGizmo::cancel(Ctx& ctx) {
    if(dragging && EntityExists(ctx,entity)) {
        SetPosition(ctx,entity,before.position);
        SetRotation(ctx,entity,before.rotation);
        SetScale(ctx,entity,before.scale);
    }
    if(lens_drag && HasCamera(ctx,entity)) SetCameraFOV(ctx,entity,initial_fov);
    lens_drag=false;
    dragging=false;
    over=false;
    ImGuizmo::Enable(false);
    ImGuizmo::Enable(true);
}
void SceneGizmo::configure(Ctx& ctx,const Json& settings) {
    cancel(ctx);
    entity={settings.value("entity",std::string{})};
    camera_aspect=settings.value("camera_aspect",0.);
    cameras=settings.value("cameras",std::vector<std::string>{});
    lines=settings.value("lines",Json::array());
    wire_entity=settings.value("wire_entity",std::string{});
    tool=settings.value("tool",std::string("Select"));
    local=settings.value("local",false); grid=settings.value("grid",false);
    snap=settings.value("snap",false); step=std::clamp(settings.value("step",1.),.001,10000.);
}
void SceneGizmo::overlays(Ctx& ctx,const glm::mat4& view,const glm::mat4& projection) {
    auto* draw=ImGui::GetForegroundDrawList();
    const auto size=ImGui::GetIO().DisplaySize;
    const glm::dmat4 vp=glm::dmat4(projection)*glm::dmat4(view);
    auto screen=[&](Vec3 world,ImVec2& pixel) {
        auto h=vp*glm::dvec4(world,1);
        if(h.w<=.001 || h.z<0 || h.z>h.w) return false;
        pixel={float((.5+.5*h.x/h.w)*size.x),float((.5-.5*h.y/h.w)*size.y)};
        return true;
    };
    auto line=[&](Vec3 a,Vec3 b,ImU32 color) {
        ImVec2 p,q;
        if(screen(a,p) && screen(b,q)) draw->AddLine(p,q,color,1.5f);
    };
    if(!lines.empty() && (wire_entity.empty() || EntityExists(ctx,{wire_entity}))) {
        const auto world=wire_entity.empty()?glm::dmat4(1):GetWorldMatrix(ctx,{wire_entity});
        for(const auto& pair:lines) {
            auto vertex=[&](int i){const auto& p=pair[i]; return Vec3(world*glm::dvec4(double(p[0]),double(p[1]),double(p[2]),1));};
            line(vertex(0),vertex(1),IM_COL32(75,245,165,200));
        }
    }
    for(const auto& id:cameras) {
        EntityRef cam{id};
        if(!HasCamera(ctx,cam)) continue;
        const double aspect=camera_aspect>0?camera_aspect:size.x/std::max(size.y,1.f);
        auto lens=CameraMatrices(ctx,cam,aspect);
        if(!lens) continue;
        const auto pose=glm::inverse(lens->first);
        const Vec3 eye(pose[3]);
        const bool ortho=lens->second[3][3]!=0;
        const double half=ortho?GetCameraSize(ctx,cam)*.5:std::tan(glm::radians(GetCameraFOV(ctx,cam)*.5));
        Vec3 corners[4];
        const ImU32 amber=IM_COL32(255,183,67,255);
        for(int i=0;i<4;++i) {
            const double x=(i==0 || i==3?-1:1)*half*aspect, y=(i<2?-1:1)*half;
            corners[i]=Vec3(pose*glm::dvec4(x,y,-1,1));
            line(ortho?Vec3(pose*glm::dvec4(x,y,0,1)):eye,corners[i],amber);
        }
        for(int i=0;i<4;++i) line(corners[i],corners[(i+1)%4],amber);
        ImVec2 pos;
        auto near_mouse=[&](){auto m=ImGui::GetIO().MousePos;return std::hypot(m.x-pos.x,m.y-pos.y)<8;};
        if(screen(eye,pos) && near_mouse() && !over && id!=entity.id && ImGui::IsMouseClicked(0)) {
            over=true; result={{"event","entity_picked"},{"entity",id},{"x",pos.x/size.x},{"y",pos.y/size.y}};
        }
        if(id!=entity.id || ortho || !screen((corners[2]+corners[3])*.5,pos)) continue;
        draw->AddCircleFilled(pos,5,amber);
        if(!dragging && near_mouse()) {
            over=true;
            if(ImGui::IsMouseClicked(0)) {initial_fov=GetCameraFOV(ctx,cam);lens_drag=true;}
        }
        if(lens_drag) {
            over=true;
            double angle=std::clamp(initial_fov-ImGui::GetMouseDragDelta(0,0).y*.3,1.,179.);
            if(ImGui::IsMouseDown(0)) SetCameraFOV(ctx,cam,angle);
            else {
                result={{"event","camera_fov"},{"entity",id},{"fov",GetCameraFOV(ctx,cam)}};
                lens_drag=false;
            }
        }
    }
}
void SceneGizmo::render(Ctx& ctx,SDL_GPUCommandBuffer* command,SDL_GPUTexture* target,
                        const glm::mat4& view,const glm::mat4& projection) {
    begin_frame();
    ImGuizmo::BeginFrame();
    ImGuizmo::SetDrawlist(ImGui::GetForegroundDrawList());
    const auto size=ImGui::GetIO().DisplaySize;
    ImGuizmo::SetRect(0,0,size.x,size.y);
    ImGuizmo::SetOrthographic(projection[3][3]!=0);
    const auto v=glm::value_ptr(view),p=glm::value_ptr(projection);
    over=false;
    if(!lens_drag && tool!="Select" && EntityExists(ctx,entity)) {
        glm::mat4 world(GetWorldMatrix(ctx,entity));
        const auto operation=tool=="Move"?ImGuizmo::TRANSLATE:tool=="Rotate"?ImGuizmo::ROTATE:ImGuizmo::SCALE;
        const float unit=tool=="Rotate"?15.f:tool=="Scale"?.1f:float(step);
        const float increment[3]={unit,unit,unit};
        const auto changed=ImGuizmo::Manipulate(v,p,operation,local?ImGuizmo::LOCAL:ImGuizmo::WORLD,
                                                glm::value_ptr(world),nullptr,snap?increment:nullptr);
        const bool using_handle=ImGuizmo::IsUsing();
        over=ImGuizmo::IsOver() || using_handle;
        if(using_handle && !dragging) {
            before={GetPosition(ctx,entity),GetRotation(ctx,entity),GetScale(ctx,entity)};
            dragging=true;
        }
        if(changed && dragging) {
            auto parent=GetParent(ctx,entity);
            auto parent_world=parent.id.empty()?glm::dmat4(1):GetWorldMatrix(ctx,parent);
            if(std::abs(glm::determinant(parent_world))>1e-12) {
                auto pose=glm::inverse(parent_world)*glm::dmat4(world);
                if(tool=="Move") SetPosition(ctx,entity,Vec3(pose[3]));
                else {
                    Vec3 scale;
                    for(int axis=0;axis<3;++axis) {
                        scale[axis]=std::copysign(glm::length(Vec3(pose[axis])),before.scale[axis]);
                        if(std::abs(scale[axis])>1e-9) pose[axis]/=scale[axis];
                    }
                    if(tool=="Scale") SetScale(ctx,entity,scale);
                    else if(std::abs(glm::determinant(glm::dmat3(pose))-1.)<1e-4) {
                        double yaw,pitch,roll;
                        glm::extractEulerAngleYXZ(pose,yaw,pitch,roll);
                        SetRotation(ctx,entity,glm::degrees(Vec3(pitch,yaw,roll)));
                    }
                }
            }
        }
        if(dragging && !using_handle) {
            const auto prop=tool=="Move"?"position":tool=="Rotate"?"rotation":"scale";
            const auto value=tool=="Move"?GetPosition(ctx,entity):tool=="Rotate"?GetRotation(ctx,entity):GetScale(ctx,entity);
            result={{"event","gizmo_changed"},{"entity",entity.id},{"property",prop},{"value",vec_json(value)}};
            dragging=false;
        }
    }
    overlays(ctx,view,projection);
    draw(command,target);
}
}
