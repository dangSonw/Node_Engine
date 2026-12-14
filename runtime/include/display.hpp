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
#include "temporal_aa.hpp"
#include <unordered_map>
#include <SDL3/SDL.h>
#include <filesystem>
#include <memory>
#include <array>
#include <limits>
#include <list>
#include <map>
#include <span>
#include <tuple>
namespace rt {
// Position/color/UV plus the authored geometric normal.  The final three
// fields were appended so old aggregate initializers keep their defaults.
struct Vertex { float x,y,z,r,g,b,a,u=0,v=0,shade=1,nx=0,ny=0,nz=1; };
struct ModelImage;
struct ImageData {
    uint32_t width=1,height=1;
    // A repeated streamed image may already have a GPU texture. Keep its
    // encoded source for a new format or mip count. Both null means white.
    std::shared_ptr<const SDL_Surface> surface;
    std::shared_ptr<const ModelImage> previous;
    size_t bytes() const { return size_t(width)*height*4; }
    size_t storage_bytes() const { return surface ? size_t(surface->pitch)*height : 0; }
    void copy_to(void* destination) const;
};
struct ModelImage {
    explicit ModelImage(std::string_view input):encoded(input) {}
    const std::string encoded;
    std::weak_ptr<const SDL_Surface> surface;
    uint32_t width=0,height=0;
    void remember(const ImageData& image) {
        width=image.width;
        height=image.height;
        surface=image.surface;
    }
    ImageData decode() const;
};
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
struct PoseBounds {
    glm::vec3 minimum{std::numeric_limits<float>::max()}, maximum{std::numeric_limits<float>::lowest()};
    void include(glm::vec3 point) {
        minimum=glm::min(minimum,point);
        maximum=glm::max(maximum,point);
    }
    bool outside_view(const glm::mat4& clip,glm::vec3 padding) const;
};
struct JointBounds {
    int skin;
    size_t joint_or_node;
    PoseBounds bounds;
};
struct RigidPoint {
    glm::vec3 position;
    uint32_t binding; // Direct joint, or an influence count and table offset.
    bool operator==(const RigidPoint&) const = default;
};
struct RigidVertex {
    RigidPoint point;
    float r,g,b,a,u,v;
};
struct SkinBuffer {
    SDL_GPUDevice* gpu=nullptr;
    SDL_GPUBuffer* vertex=nullptr;
    SDL_GPUBuffer* palette=nullptr;
    SDL_GPUTransferBuffer* transfer=nullptr;
    uint32_t capacity=0;
    ~SkinBuffer() {
        if(vertex) SDL_ReleaseGPUBuffer(gpu,vertex);
        if(palette) SDL_ReleaseGPUBuffer(gpu,palette);
        if(transfer) SDL_ReleaseGPUTransferBuffer(gpu,transfer);
    }
};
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
class ImageDecoders;
std::shared_ptr<ImageDecoders> CreateImageDecoders();
// Scoped to one scene preparation or one synchronous cell transition.
class ModelImages {
    // Each key views the immutable string owned by the corresponding value.
    std::map<std::string_view,std::shared_ptr<ModelImage>> images;
    size_t key_bytes=0;
public:
    std::shared_ptr<ModelImage> slot(std::string_view encoded);
};
MeshData LoadGltf(const std::filesystem::path&,ImageDecoders* decoders=nullptr,ModelImages* shared=nullptr);
using SceneImages=std::map<std::filesystem::path,ImageData>;
MeshData LoadSprite(const std::filesystem::path&,const Json&,SceneImages&);
MeshData LoadTilemap(const MeshData& atlas,const Json&,const Json&);
MeshData LoadRuntimeTexture(const std::filesystem::path&,const std::string&,SceneImages&);
using GpuTexture=std::shared_ptr<SDL_GPUTexture>;
struct GpuMesh {
    uint64_t resource_bytes=0;
    SDL_GPUDevice* gpu=nullptr;
    SDL_GPUBuffer* vertex=nullptr;
    SDL_GPUBuffer* index=nullptr;
    std::vector<GpuTexture> textures;
    std::vector<glm::vec2> texels;
    std::vector<SDL_GPUSampler*> samplers;
    std::vector<MaterialData> materials;
    std::vector<MeshPart> parts;
    Vec3 minimum{0}, maximum{0};
    std::shared_ptr<const AnimationAsset> animation;
    std::vector<Vertex> vertices;
    std::vector<DeformVertex> deformation;
    std::vector<JointBounds> joint_bounds;
    SDL_GPUComputePipeline* skin_pipeline=nullptr; // Owned by Display.
    uint32_t compute_vertex_count=0;
    std::vector<SkinInfluence> influences;
    std::vector<RigidPoint> sort_points;
    std::vector<uint32_t> sort_ends;
    std::vector<std::shared_ptr<SkinBuffer>> spare_skins;
    std::vector<glm::vec3> pick_positions;
    std::vector<uint32_t> pick_indices;
    static glm::vec3 wind_padding(float strength,float height) {
        const float bend=std::abs(strength)*std::max(0.f,height);
        return {bend,0,.35f*bend};
    }
    glm::vec3 wind_padding(float strength) const { return wind_padding(strength,float(maximum.y)); }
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
        return PoseBounds{glm::vec3(minimum),glm::vec3(maximum)}.outside_view(clip,padding);
    }
    ~GpuMesh() {
        if(vertex) SDL_ReleaseGPUBuffer(gpu,vertex);
        if(index) SDL_ReleaseGPUBuffer(gpu,index);
        for(auto* sampler:samplers) if(sampler) SDL_ReleaseGPUSampler(gpu,sampler);
    }
};
struct GpuDeformation {
    SDL_GPUDevice* gpu=nullptr;
    SDL_GPUBuffer* vertex=nullptr;
    SDL_GPUTransferBuffer* transfer=nullptr;
    std::shared_ptr<GpuMesh> mesh;
    std::shared_ptr<SkinBuffer> group;
    uint32_t offset=0;
    SDL_GPUBufferBinding binding() const { return {group ? group->vertex : vertex,offset}; }
    std::vector<MeshPart> parts;
    AnimationPose pose;
    PoseBounds bounds;
    bool sampled=false, uploaded=false, pose_changed=false;
    void sample(AnimationPose next);
    void upload(SDL_GPUCopyPass*);
    ~GpuDeformation() {
        if(vertex) SDL_ReleaseGPUBuffer(gpu,vertex);
        if(transfer) SDL_ReleaseGPUTransferBuffer(gpu,transfer);
    }
};
struct RigidPass {
    uint32_t dispatches=0;
    uint64_t bytes=0,output_bytes=0;
    void record(SDL_GPUCommandBuffer*,std::span<GpuDeformation*> poses);
};
enum class DrawPass { Camera, Shadow, Mirror };
struct VisibleDraw {
    const RenderEntity& entity;
    const GpuMesh& mesh;
    const GpuDeformation* deformation;
};
class Display {
public:
    std::shared_ptr<ImageDecoders> image_decoders=CreateImageDecoders();
    SDL_Window* window=nullptr;
    SDL_GPUDevice* gpu=nullptr;
    SDL_GPUGraphicsPipeline* grid_pipeline=nullptr;
    SDL_GPUGraphicsPipeline* sky_pipeline=nullptr;
    SDL_GPUTexture* depth=nullptr;
    SDL_GPUTexture* scaled_color=nullptr;
    std::unique_ptr<UiRenderer> ui_renderer;
    std::map<std::string,std::shared_ptr<GpuMesh>> meshes;
    std::map<std::string,std::shared_ptr<GpuDeformation>> deformations;
    const std::vector<VisibleDraw>& prepare_draws(AnimationUploads&,const std::vector<RenderEntity>&,
                                                  const glm::mat4& vp,DrawPass,const std::string& surface={});
    uint32_t width=0,height=0;
    uint32_t scene_width=0,scene_height=0;
    uint64_t draws=0,triangles=0,culled=0,lod_swaps=0,shadow_triangles=0,mirror_triangles=0;
    uint64_t cached_mesh_bytes=0,stream_reuses=0;
    uint64_t stream_load_ns=0,stream_upload_ns=0,stream_loads=0;
    uint64_t acquire_ns=0,submit_ns=0;
    uint64_t staged_bytes=0,staged_hits=0;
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
    std::unique_ptr<WeatherShelter> shelter;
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
    bool stage_mesh(const std::string& key,const MeshData&,uint64_t cache_budget,uint64_t frame_budget);
    bool stream_meshes(const Ctx&,const std::filesystem::path& root,
                       std::map<std::string,MeshData>* prefetched=nullptr,
                       std::set<std::string>* adjacent=nullptr);
    void ensure_ui_renderer();
    void frame_scene(const Ctx&,const std::string& entity={});
    struct Hit { std::string id; Vec3 point, normal; };
    std::pair<Vec3,Vec3> screen_ray(double x,double y) const;
    std::optional<Hit> intersect(Ctx&, Vec3 origin, Vec3 direction, const std::string& exclude={}) const;
    Json placement(Ctx&, EntityRef, bool align, std::optional<glm::dvec2> screen) const;
    void render(Ctx&,EntityRef camera={},const std::filesystem::path& thumbnail={},bool show_hud=true);
    void prepare_ui(Ctx&,const std::filesystem::path& root);
    void update_ui(Ctx&);
    void validate_checkpoint_resources(const Ctx&) const;
    void screenshot(const std::filesystem::path&);
private:
    struct SpareMesh {
        std::shared_ptr<GpuMesh> mesh;
        std::list<std::string>::iterator position;
    };
    std::map<std::string,SpareMesh> spare_meshes;
    std::map<std::string,std::shared_ptr<GpuMesh>> staged_meshes;
    bool staging_failed=false;
    std::list<std::string> retirement_order;
    // A distance upgrade and a pixel downgrade may both apply to the same mesh.
    struct LodState {
        std::string source;
        std::optional<bool> near, coarse;
        uint64_t seen=0;
    };
    std::unordered_map<std::string,LodState> lod_history;
    uint64_t lod_frame=0;
    std::string lod_camera;
    std::unique_ptr<TemporalAA> temporal;
    bool temporal_failed=false;
    struct MeshPipelines {
        bool basic;
        SDL_GPUGraphicsPipeline *opaque=nullptr, *blended=nullptr, *motion=nullptr;
        SDL_GPUGraphicsPipeline *skin=nullptr, *skin_motion=nullptr;
        bool skin_failed=false,skin_motion_failed=false;
        void release(SDL_GPUDevice*);
    };
    MeshPipelines standard{false},basic{true};
    bool basic_failed=false,basic_motion_failed=false;
    MeshPipelines& scene_pipelines(bool simple,bool motion);
    SDL_GPUGraphicsPipeline* skin_draw_pipeline(MeshPipelines&,bool motion);
    struct SkinKernel {
        SDL_GPUComputePipeline* pipeline=nullptr;
        bool unavailable=false;
    } rigid_skin, weighted_skin, storage_skin;
    std::vector<uint32_t> prepare_animation(GpuMesh&,const MeshData&);
    struct TextureKey {
        // A streamed mesh may release its pixels before the next mesh is
        // decoded. Compare ownership so a recycled address cannot match.
        std::weak_ptr<const SDL_Surface> surface;
        SDL_GPUTextureFormat format;
        uint32_t levels;
        bool operator<(const TextureKey& other) const {
            if(surface.owner_before(other.surface)) return true;
            if(other.surface.owner_before(surface)) return false;
            return std::tie(format,levels)<std::tie(other.format,other.levels);
        }
    };
    // Meshes own the allocations. Eviction or a failed speculative upload
    // must release its last texture even while the batch is still open.
    using SharedTextures=std::map<TextureKey,std::weak_ptr<SDL_GPUTexture>>;
    SharedTextures staged_textures;
    std::shared_ptr<GpuMesh> upload_mesh(const MeshData&,SharedTextures* shared=nullptr);
    void configure_scene_pipeline(SDL_GPUTextureFormat);
    void update_animations(const Ctx&,const std::vector<RenderEntity>&);
    std::filesystem::path capture_path;
};
}
