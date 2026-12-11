#pragma once
#include "runtime.hpp"
#include "ui_renderer.hpp"
#include "play_settings.hpp"
#include "scene_gizmo.hpp"
#include "gpu_timer.hpp"
#include "shadow_map.hpp"
#include "reflections.hpp"
#include "vk_ray_query.hpp"
#include "scene_effects.hpp"
#include <SDL3/SDL.h>
#include <filesystem>
#include <memory>
#include <array>
#include <limits>
namespace rt {
// Position/color/UV plus the authored geometric normal.  The final three
// fields were appended so old aggregate initializers keep their defaults.
struct Vertex { float x,y,z,r,g,b,a,u=0,v=0,shade=1,nx=0,ny=0,nz=1; };
struct ImageData { uint32_t width=1,height=1; std::vector<uint8_t> rgba{255,255,255,255}; };
struct MaterialData {
    glm::vec4 base_color{1};
    size_t image=0;
    SDL_GPUSamplerCreateInfo sampler{};
    bool mipmaps=false, unlit=false;
    // 0 = opaque, 1 = mask, 2 = blend, matching the fragment uniform.
    int alpha_mode=0;
    float alpha_cutoff=.5f;
    float metallic=0, roughness=1, normal_scale=1;
    glm::vec3 emission{0};
    std::size_t normal_image=std::numeric_limits<std::size_t>::max();
};
struct IndexCluster { uint32_t first,count; glm::vec3 center,extent; };
struct MeshPart {
    uint32_t first=0,count=0;
    size_t material=0;
    glm::vec3 center{0};
    size_t node=0;
    int skin=-1;
    std::vector<IndexCluster> clusters;
    // Returns the number of triangles submitted; adjacent visible ranges share a draw.
    uint64_t submit(SDL_GPURenderPass*,const glm::mat4& clip,glm::vec3 padding,
                    uint32_t instances,uint64_t& calls,bool cull=true) const;
};
struct DeformVertex { glm::vec3 position; std::array<SkinInfluence,16> weights{}; size_t count=0; };
struct MeshData {
    std::vector<Vertex> vertices;
    std::vector<uint32_t> indices;
    std::vector<ImageData> images;
    std::vector<MaterialData> materials;
    std::vector<MeshPart> parts;
    Vec3 minimum{0}, maximum{0};
    std::shared_ptr<const AnimationAsset> animation;
    std::vector<DeformVertex> deformation;
};
MeshData LoadGltf(const std::filesystem::path&);
MeshData LoadSprite(const std::filesystem::path&,const Json&);
MeshData LoadTilemap(const std::filesystem::path&,const Json&,const Json&);
MeshData LoadRuntimeTexture(const std::filesystem::path&,const std::string&,const std::string& filter="linear");
struct GpuMesh {
    SDL_GPUDevice* gpu=nullptr;
    SDL_GPUBuffer* vertex=nullptr;
    SDL_GPUBuffer* index=nullptr;
    std::vector<SDL_GPUTexture*> textures;
    std::vector<glm::vec2> texels;
    std::vector<SDL_GPUSampler*> samplers;
    std::vector<SDL_GPUSampler*> normal_samplers;
    std::vector<MaterialData> materials;
    std::vector<MeshPart> parts;
    Vec3 minimum{0}, maximum{0};
    std::shared_ptr<const AnimationAsset> animation;
    std::vector<Vertex> vertices;
    std::vector<DeformVertex> deformation;
    std::vector<glm::vec3> pick_positions;
    std::vector<uint32_t> pick_indices;
    glm::vec3 wind_padding(float strength) const {
        const float bend=std::abs(strength)*std::max(0.f,float(maximum.y));
        return {bend,0,.35f*bend};
    }
    float screen_pixels(const glm::mat4& clip, glm::vec2 viewport) const {
        glm::vec2 lo(1e30f),hi(-1e30f);
        for(unsigned corner=0;corner<8;++corner) {
            const glm::vec3 p{float(corner&1 ? maximum.x:minimum.x),float(corner&2 ? maximum.y:minimum.y),
                              float(corner&4 ? maximum.z:minimum.z)};
            const auto h=clip*glm::vec4(p,1);
            if(h.w<=.001f) return std::numeric_limits<float>::max();
            const auto xy=glm::vec2(h)/h.w;
            lo=glm::min(lo,xy); hi=glm::max(hi,xy);
        }
        auto size=(hi-lo)*viewport*.5f;
        return std::max(size.x,size.y);
    }
    bool outside_view(const glm::mat4& clip, glm::vec3 padding={0,0,0}) const {
        if(animation) return false;
        // Clip-space plane tests against the support point of the local AABB.
        const auto rows=glm::transpose(clip);
        for(const auto& plane:{rows[3]+rows[0],rows[3]-rows[0],rows[3]+rows[1],
                               rows[3]-rows[1],rows[2],rows[3]-rows[2]}) {
            auto corner=glm::mix(glm::vec3(minimum)-padding,glm::vec3(maximum)+padding,glm::greaterThan(glm::vec3(plane),glm::vec3(0)));
            if(glm::dot(plane,glm::vec4(corner,1))<-.001f) return true;
        }
        return false;
    }
    ~GpuMesh() {
        if(vertex) SDL_ReleaseGPUBuffer(gpu,vertex);
        if(index) SDL_ReleaseGPUBuffer(gpu,index);
        for(auto* texture:textures) if(texture) SDL_ReleaseGPUTexture(gpu,texture);
        for(auto* sampler:samplers) if(sampler) SDL_ReleaseGPUSampler(gpu,sampler);
        for(auto* sampler:normal_samplers) if(sampler) SDL_ReleaseGPUSampler(gpu,sampler);
    }
};
struct GpuDeformation {
    SDL_GPUDevice* gpu=nullptr;
    SDL_GPUBuffer* vertex=nullptr;
    SDL_GPUTransferBuffer* transfer=nullptr;
    std::shared_ptr<GpuMesh> mesh;
    std::vector<MeshPart> parts;
    ~GpuDeformation() {
        if(vertex) SDL_ReleaseGPUBuffer(gpu,vertex);
        if(transfer) SDL_ReleaseGPUTransferBuffer(gpu,transfer);
    }
};
class Display {
public:
    SDL_Window* window=nullptr;
    SDL_GPUDevice* gpu=nullptr;
    SDL_GPUGraphicsPipeline* pipeline=nullptr;
    SDL_GPUGraphicsPipeline* blend_pipeline=nullptr;
    SDL_GPUGraphicsPipeline* grid_pipeline=nullptr;
    SDL_GPUGraphicsPipeline* sky_pipeline=nullptr;
    SDL_GPUTexture* depth=nullptr;
    SDL_GPUTexture* scaled_color=nullptr;
    std::unique_ptr<UiRenderer> ui_renderer;
    std::map<std::string,std::shared_ptr<GpuMesh>> meshes;
    std::map<std::pair<std::string,std::string>,std::unique_ptr<GpuDeformation>> deformations;
    uint32_t width=0,height=0;
    uint32_t scene_width=0,scene_height=0;
    uint64_t draws=0,triangles=0,culled=0,lod_swaps=0,shadow_triangles=0,mirror_triangles=0;
    double render_scale=1, thumbnail_aspect=16./9;
    glm::mat4 inverse_view_projection{1};
    bool analytic_sky=false;
    bool pick_camera_valid=false, editor_geometry=false;
    std::unique_ptr<SceneGizmo> gizmo;
    std::unique_ptr<PlaySettings> play_settings;
    std::unique_ptr<SceneEffects> scene_effects;
    mutable std::unique_ptr<VulkanRayQuery> ray_query;
    std::unique_ptr<Reflections> reflections;
    std::unique_ptr<ShadowMap> shadow_map;
    std::unique_ptr<GpuTimer> gpu_timer;
    std::set<std::string> isolated;
    bool flat_view=false;
    Vec3 orbit_back() const;
    Vec3 navigation_anchor(Ctx&,double x,double y) const;
    void pan(double dx,double dy,double depth);
    void zoom(Ctx&,double x,double y,double steps,bool anchor);
    double yaw=35, pitch=20, distance=5;
    bool auto_frame=true, needs_initial_frame=true;
    bool game_camera=true;
    bool uses_game_camera(const Ctx& c) const { return game_camera && !GetActiveCamera(c).id.empty(); }
    std::filesystem::path completed_capture;
    std::filesystem::path pass_capture_directory;
    Json completed_passes;
    Vec3 target{0};
    SDL_GPUTextureFormat scene_format=SDL_GPU_TEXTUREFORMAT_INVALID;
    SDL_GPUGraphicsPipeline* post_pipeline=nullptr;
    SDL_GPUSampler* post_sampler=nullptr;
    Display();
    ~Display();
    void upload(const std::map<std::string,MeshData>&,const Ctx&);
    std::map<std::string,std::shared_ptr<GpuMesh>> prepare_upload(const std::map<std::string,MeshData>&);
    void commit_upload(std::map<std::string,std::shared_ptr<GpuMesh>>&&) noexcept;
    void ensure_ui_renderer();
    void frame_scene(const Ctx&,const std::string& entity={});
    struct Hit { std::string id; Vec3 point, normal; };
    std::pair<Vec3,Vec3> screen_ray(double x,double y) const;
    std::optional<Hit> intersect(Ctx&, Vec3 origin, Vec3 direction, const std::string& exclude={}) const;
    Json placement(Ctx&, EntityRef, bool align, std::optional<glm::dvec2> screen) const;
    void render(Ctx&,EntityRef camera={},const std::filesystem::path& thumbnail={});
    void prepare_ui(Ctx&,const std::filesystem::path& root);
    void update_ui(Ctx&);
    void validate_checkpoint_resources(const Ctx&) const;
    void screenshot(const std::filesystem::path&);
private:
    void configure_scene_pipeline(SDL_GPUTextureFormat);
    void update_animations(const Ctx&,const std::vector<RenderEntity>&);
    std::filesystem::path capture_path;
};
}
