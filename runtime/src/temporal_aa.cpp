#include "temporal_aa.hpp"
#include "shadow_map.hpp"
#include <glm/gtc/matrix_inverse.hpp>

namespace rt {
namespace {
void check(bool ok) { if(!ok) throw std::runtime_error(SDL_GetError()); }
// Halton(2,3) in pixel units. Start cuts with an unjittered reference.
glm::vec2 jitter(uint64_t frame) {
    static constexpr glm::vec2 samples[]={{0,-1.f/6},{-.25f,1.f/6},{.25f,-7.f/18},{-.375f,-1.f/18},
                                          {.125f,5.f/18},{-.125f,-5.f/18},{.375f,1.f/18},{-.4375f,7.f/18}};
    return frame?samples[(frame-1)%std::size(samples)]:glm::vec2(0);
}
}
TemporalAA::~TemporalAA() {
    for(auto* image:{motion,history[0],history[1]}) if(image) SDL_ReleaseGPUTexture(gpu,image);
    for(auto* sampler:{linear,nearest}) if(sampler) SDL_ReleaseGPUSampler(gpu,sampler);
    if(resolve_pipeline) SDL_ReleaseGPUGraphicsPipeline(gpu,resolve_pipeline);
}
void TemporalAA::initialize(Uint32 w,Uint32 h) {
    width=w;
    height=h;
    const auto format=SDL_GPU_TEXTUREFORMAT_R16G16B16A16_FLOAT;
    SDL_GPUColorTargetDescription target{};
    target.format=format;
    SDL_GPUGraphicsPipelineCreateInfo info{};
    auto release=[this](SDL_GPUShader* shader){SDL_ReleaseGPUShader(gpu,shader);};
    using Shader=std::unique_ptr<SDL_GPUShader,decltype(release)>;
    Shader vs(LoadDisplayShader(gpu,"UiComposite.vert.spv",SDL_GPU_SHADERSTAGE_VERTEX,0),release);
    Shader fs(LoadDisplayShader(gpu,"Temporal.frag.spv",SDL_GPU_SHADERSTAGE_FRAGMENT,1,3),release);
    info.vertex_shader=vs.get();
    info.fragment_shader=fs.get();
    info.primitive_type=SDL_GPU_PRIMITIVETYPE_TRIANGLELIST;
    info.target_info.num_color_targets=1;
    info.target_info.color_target_descriptions=&target;
    resolve_pipeline=SDL_CreateGPUGraphicsPipeline(gpu,&info);
    check(resolve_pipeline!=nullptr);

    SDL_GPUSamplerCreateInfo sampler{};
    sampler.address_mode_u=sampler.address_mode_v=sampler.address_mode_w=SDL_GPU_SAMPLERADDRESSMODE_CLAMP_TO_EDGE;
    nearest=SDL_CreateGPUSampler(gpu,&sampler);
    sampler.min_filter=sampler.mag_filter=SDL_GPU_FILTER_LINEAR;
    linear=SDL_CreateGPUSampler(gpu,&sampler);
    check(nearest && linear);

    SDL_GPUTextureCreateInfo image{};
    image.type=SDL_GPU_TEXTURETYPE_2D;
    image.format=format;
    image.width=w;
    image.height=h;
    image.num_levels=image.layer_count_or_depth=1;
    image.sample_count=SDL_GPU_SAMPLECOUNT_1;
    image.usage=SDL_GPU_TEXTUREUSAGE_SAMPLER|SDL_GPU_TEXTUREUSAGE_COLOR_TARGET;
    for(auto slot:{&motion,&history[0],&history[1]}) {
        *slot=SDL_CreateGPUTexture(gpu,&image);
        check(*slot!=nullptr);
    }
}
glm::mat4 TemporalAA::begin(const std::string& camera,const glm::mat4& view,const glm::mat4& projection,double time) {
    const auto pose=glm::inverse(view);
    if(camera!=last_camera || projection!=last_projection || time<last_time || time-last_time>.25 ||
       glm::distance(glm::vec3(pose[3]),glm::vec3(last_pose[3]))>2.f ||
       glm::dot(pose[2],last_pose[2])<.9f || glm::dot(pose[1],last_pose[1])<.9f) {
        frames=0;
        previous_models.clear();
    }
    last_camera=camera;
    last_pose=pose;
    last_projection=projection;
    last_time=time;
    glm::mat4 shift(1.f);
    const auto offset=jitter(frames);
    shift[3][0]=2*offset.x/width;
    shift[3][1]=-2*offset.y/height;
    const auto jittered=shift*projection;
    current_vp=jittered*view;
    return jittered;
}
void TemporalAA::previous(Previous& previous,size_t index,const RenderEntity& entity) const {
    if(!index) {
        previous.vp=frames?previous_vp:current_vp;
        previous.wind=glm::vec4(frames && entity.wind!=glm::vec2(0)?last_wind:entity.wind,0,0);
    }
    const auto old=previous_models.find(entity.id);
    previous.models[index]=old==previous_models.end()?entity.matrix:old->second;
}
SDL_GPUTexture* TemporalAA::resolve(SDL_GPUCommandBuffer* command,SDL_GPUTexture* scene,
                                    const std::vector<RenderEntity>& entities,glm::vec2 wind) {
    SDL_GPUColorTargetInfo dst{};
    dst.texture=history[output];
    dst.load_op=SDL_GPU_LOADOP_DONT_CARE;
    dst.store_op=SDL_GPU_STOREOP_STORE;
    auto* pass=SDL_BeginGPURenderPass(command,&dst,1,nullptr);
    check(pass!=nullptr);
    SDL_BindGPUGraphicsPipeline(pass,resolve_pipeline);
    SDL_GPUTextureSamplerBinding sources[]={{scene,nearest},{motion,nearest},{frames?history[1-output]:scene,linear}};
    SDL_BindGPUFragmentSamplers(pass,0,sources,3);
    const auto correction=frames?jitter(frames)-jitter(frames-1):glm::vec2(0);
    const glm::vec4 settings[]={{1.f/width,1.f/height,frames?1.f:0.f,0},{correction,0,0}};
    SDL_PushGPUFragmentUniformData(command,0,&settings,sizeof(settings));
    SDL_DrawGPUPrimitives(pass,3,1,0,0);
    SDL_EndGPURenderPass(pass);

    output=1-output;
    ++frames;
    previous_vp=current_vp;
    last_wind=wind;
    previous_models.clear();
    previous_models.reserve(entities.size());
    for(const auto& entity:entities) previous_models.emplace(entity.id,entity.matrix);
    return dst.texture;
}
}
