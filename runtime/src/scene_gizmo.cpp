#define GLM_ENABLE_EXPERIMENTAL
#include "scene_gizmo.hpp"
#include "runtime.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <glm/gtx/euler_angles.hpp>
#include <imgui.h>
#include <imgui_impl_sdl3.h>
#include <imgui_impl_sdlgpu3.h>
#include <ImGuizmo.h>

namespace rt {
SceneGizmo::SceneGizmo(SDL_GPUDevice* device,SDL_Window* window):gpu(device) {
    IMGUI_CHECKVERSION();
    imgui=ImGui::CreateContext();
    ImGui::GetIO().IniFilename=nullptr;
    ImGui::GetIO().LogFilename=nullptr;
    ImGui::GetIO().ConfigFlags|=ImGuiConfigFlags_NoMouseCursorChange;
    ImGui_ImplSDLGPU3_InitInfo info{};
    info.Device=gpu;
    info.ColorTargetFormat=SDL_GetGPUSwapchainTextureFormat(gpu,window);
    if(!ImGui_ImplSDL3_InitForSDLGPU(window)) {
        ImGui::DestroyContext(imgui);
        throw std::runtime_error("Cannot initialize editor pointer input");
    }
    if(!ImGui_ImplSDLGPU3_Init(&info)) {
        ImGui_ImplSDL3_Shutdown();
        ImGui::DestroyContext(imgui);
        throw std::runtime_error("Cannot initialize GPU transform handles");
    }
    ImGuizmo::SetImGuiContext(imgui);
}
SceneGizmo::~SceneGizmo() {
    ImGui::SetCurrentContext(imgui);
    ImGui_ImplSDLGPU3_Shutdown();
    ImGui_ImplSDL3_Shutdown();
    ImGui::DestroyContext(imgui);
}
void SceneGizmo::input(const SDL_Event& event) {
    ImGui::SetCurrentContext(imgui);
    ImGui_ImplSDL3_ProcessEvent(&event);
}
void SceneGizmo::cancel(Ctx& ctx) {
    if(dragging && EntityExists(ctx,entity)) {
        SetPosition(ctx,entity,before.position);
        SetRotation(ctx,entity,before.rotation);
        SetScale(ctx,entity,before.scale);
    }
    dragging=false;
    over=false;
    ImGuizmo::Enable(false);
    ImGuizmo::Enable(true);
}
void SceneGizmo::configure(Ctx& ctx,const Json& settings) {
    cancel(ctx);
    entity={settings.value("entity",std::string{})};
    tool=settings.value("tool",std::string("Select"));
    local=settings.value("local",false); grid=settings.value("grid",false);
    snap=settings.value("snap",false); step=std::clamp(settings.value("step",1.),.001,10000.);
}
void SceneGizmo::render(Ctx& ctx,SDL_GPUCommandBuffer* command,SDL_GPUTexture* target,
                        const glm::mat4& view,const glm::mat4& projection) {
    ImGui::SetCurrentContext(imgui);
    ImGui_ImplSDLGPU3_NewFrame();
    ImGui_ImplSDL3_NewFrame();
    ImGui::NewFrame();
    ImGuizmo::BeginFrame();
    ImGuizmo::SetDrawlist(ImGui::GetForegroundDrawList());
    const auto size=ImGui::GetIO().DisplaySize;
    ImGuizmo::SetRect(0,0,size.x,size.y);
    ImGuizmo::SetOrthographic(projection[3][3]!=0);
    const auto v=glm::value_ptr(view),p=glm::value_ptr(projection);
    over=false;
    if(tool!="Select" && EntityExists(ctx,entity)) {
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
    ImGui::Render();
    auto* data=ImGui::GetDrawData();
    if(!data || !data->TotalVtxCount) return;
    ImGui_ImplSDLGPU3_PrepareDrawData(data,command);
    SDL_GPUColorTargetInfo color{};
    color.texture=target; color.load_op=SDL_GPU_LOADOP_LOAD; color.store_op=SDL_GPU_STOREOP_STORE;
    auto* pass=SDL_BeginGPURenderPass(command,&color,1,nullptr);
    if(!pass) throw std::runtime_error(SDL_GetError());
    ImGui_ImplSDLGPU3_RenderDrawData(data,command,pass);
    SDL_EndGPURenderPass(pass);
}
}
