#include "display.hpp"
#include "reflections.hpp"
#include "water.hpp"
#include "atmosphere.hpp"
#include <glm/gtc/matrix_transform.hpp>
namespace rt {
namespace {
void check(bool ok) { if(!ok) throw std::runtime_error(SDL_GetError()); }
SDL_GPUTexture* target(SDL_GPUDevice* gpu,int w,int h,SDL_GPUTextureFormat format,bool depth=false) {
    SDL_GPUTextureCreateInfo i{};
    i.type=SDL_GPU_TEXTURETYPE_2D; i.width=w; i.height=h; i.sample_count=SDL_GPU_SAMPLECOUNT_1;
    i.num_levels=i.layer_count_or_depth=1; i.format=format;
    i.usage=(depth?SDL_GPU_TEXTUREUSAGE_DEPTH_STENCIL_TARGET:SDL_GPU_TEXTUREUSAGE_COLOR_TARGET)|SDL_GPU_TEXTUREUSAGE_SAMPLER;
    auto* t=SDL_CreateGPUTexture(gpu,&i); check(t!=nullptr); return t;
}
SDL_GPUGraphicsPipeline* pipeline(SDL_GPUDevice* gpu,const char* frag,int samplers,SDL_GPUTextureFormat format,bool mesh) {
    auto* vs=LoadDisplayShader(gpu,mesh?"Mirror.vert.spv":"UiComposite.vert.spv",SDL_GPU_SHADERSTAGE_VERTEX,mesh?1:0);
    auto* fs=LoadDisplayShader(gpu,frag,SDL_GPU_SHADERSTAGE_FRAGMENT,samplers==7?2:1,samplers);
    SDL_GPUColorTargetDescription color{}; color.format=format;
    SDL_GPUGraphicsPipelineCreateInfo p{};
    p.vertex_shader=vs; p.fragment_shader=fs; p.primitive_type=SDL_GPU_PRIMITIVETYPE_TRIANGLELIST;
    p.target_info.num_color_targets=1; p.target_info.color_target_descriptions=&color;
    SDL_GPUVertexBufferDescription vb{}; vb.pitch=sizeof(Vertex);
    SDL_GPUVertexAttribute attr[3]={{0,0,SDL_GPU_VERTEXELEMENTFORMAT_FLOAT3,0},{1,0,SDL_GPU_VERTEXELEMENTFORMAT_FLOAT4,12},{2,0,SDL_GPU_VERTEXELEMENTFORMAT_FLOAT2,28}};
    if(mesh) {
        p.vertex_input_state={&vb,1,attr,3};
        p.target_info.has_depth_stencil_target=true; p.target_info.depth_stencil_format=SDL_GPU_TEXTUREFORMAT_D32_FLOAT;
        p.depth_stencil_state.enable_depth_test=p.depth_stencil_state.enable_depth_write=true;
        p.depth_stencil_state.compare_op=SDL_GPU_COMPAREOP_LESS_OR_EQUAL;
    }
    auto* result=SDL_CreateGPUGraphicsPipeline(gpu,&p);
    SDL_ReleaseGPUShader(gpu,vs); SDL_ReleaseGPUShader(gpu,fs); check(result!=nullptr); return result;
}
SDL_GPURenderPass* begin(SDL_GPUCommandBuffer* cmd,SDL_GPUTexture* dst,SDL_GPUTexture* z=nullptr) {
    SDL_GPUColorTargetInfo c{}; c.texture=dst; c.load_op=SDL_GPU_LOADOP_CLEAR; c.store_op=SDL_GPU_STOREOP_STORE;
    SDL_GPUDepthStencilTargetInfo d{}; d.texture=z; d.clear_depth=1; d.load_op=SDL_GPU_LOADOP_CLEAR;
    d.store_op=SDL_GPU_STOREOP_DONT_CARE; d.stencil_load_op=SDL_GPU_LOADOP_DONT_CARE; d.stencil_store_op=SDL_GPU_STOREOP_DONT_CARE;
    auto* p=SDL_BeginGPURenderPass(cmd,&c,1,z?&d:nullptr); check(p!=nullptr); return p;
}
}
Reflections::Reflections(SDL_GPUDevice* device):gpu(device) {
    SDL_GPUSamplerCreateInfo s{};
    s.address_mode_u=s.address_mode_v=s.address_mode_w=SDL_GPU_SAMPLERADDRESSMODE_CLAMP_TO_EDGE;
    nearest=SDL_CreateGPUSampler(gpu,&s);
    s.min_filter=s.mag_filter=SDL_GPU_FILTER_LINEAR;
    linear=SDL_CreateGPUSampler(gpu,&s); check(nearest && linear);
    mirror=pipeline(gpu,"Mirror.frag.spv",1,SDL_GPU_TEXTUREFORMAT_R16G16B16A16_FLOAT,true);
    downsample=pipeline(gpu,"MinDepth.frag.spv",1,SDL_GPU_TEXTUREFORMAT_R32_FLOAT,false);
    resolve=pipeline(gpu,"Reflection.frag.spv",7,SDL_GPU_TEXTUREFORMAT_R16G16B16A16_FLOAT,false);
}
void Reflections::release_targets() {
    for(auto* t:{planar,mirror_depth,pyramid[0],pyramid[1],history[0],history[1]}) if(t) SDL_ReleaseGPUTexture(gpu,t);
    planar=mirror_depth=nullptr; pyramid={}; history={}; valid=false;
}
Reflections::~Reflections() {
    release_targets();
    for(auto* p:{mirror,downsample,resolve}) if(p) SDL_ReleaseGPUGraphicsPipeline(gpu,p);
    for(auto* s:{nearest,linear}) if(s) SDL_ReleaseGPUSampler(gpu,s);
}
void Reflections::resize(Uint32 w,Uint32 h,Uint32 divisor) {
    if(w==width && h==height && divisor==mirror_divisor) return;
    mirror_divisor=divisor;
    release_targets(); width=w; height=h;
    auto halfw=(w+1)/2,halfh=(h+1)/2;
    const auto mw=(w+divisor-1)/divisor,mh=(h+divisor-1)/divisor;
    planar=target(gpu,mw,mh,SDL_GPU_TEXTUREFORMAT_R16G16B16A16_FLOAT);
    mirror_depth=target(gpu,mw,mh,SDL_GPU_TEXTUREFORMAT_D32_FLOAT,true);
    for(auto& t:history) t=target(gpu,w,h,SDL_GPU_TEXTUREFORMAT_R16G16B16A16_FLOAT);
    pyramid[0]=target(gpu,halfw,halfh,SDL_GPU_TEXTUREFORMAT_R32_FLOAT);
    pyramid[1]=target(gpu,(halfw+1)/2,(halfh+1)/2,SDL_GPU_TEXTUREFORMAT_R32_FLOAT);
}
SDL_GPUTexture* Reflections::render(Display& d,AnimationUploads& uploads,SDL_GPUCommandBuffer* cmd,SDL_GPUTexture* color,
        const Json& settings,const Json& env,const Atmosphere& air,const WaterUniforms& water,const std::vector<RenderEntity>& entities,glm::mat4 view,glm::mat4 projection,double time) {
    auto id=settings.value("entity",std::string{});
    auto surface=std::find_if(entities.begin(),entities.end(),[&](const auto& e){return e.id==id;});
    if(surface==entities.end() || std::abs(glm::determinant(surface->matrix))<1e-9f) { valid=false; return color; }
    const auto& mesh=*d.meshes.at(surface->mesh);
    auto n=glm::normalize(glm::mat3(glm::transpose(glm::inverse(surface->matrix)))*glm::vec3(0,1,0));
    auto point=glm::vec3(surface->matrix*glm::vec4(0,float(mesh.maximum.y),0,1));
    auto plane=glm::vec4(n,-glm::dot(n,point));
    glm::mat4 reflection=glm::mat4(1)-2.f*glm::outerProduct(glm::vec4(n,0),plane);
    auto vp=projection*view;
    // Resolve accepts fragments within a world-space slab surrounding the plane.
    const float slab=settings.value("thickness",.08f)*glm::length(glm::vec3(glm::transpose(glm::inverse(surface->matrix))[1]));
    if(mesh.outside_view(vp*surface->matrix,{0,slab,0})) { valid=false; return color; }
    resize(d.scene_width,d.scene_height,std::clamp(settings.value("mirror_divisor",2),1,4));
    SDL_GPURenderPass* p=nullptr;
    const bool enabled=settings.value("planar",true);
    const int hz=settings.value("refresh_hz",0);
    const bool reuse=valid && hz>0 && time>mirror_time && time-mirror_time<1./hz && vp==mirror_vp &&
                     plane==mirror_plane && id==last_id && enabled==mirror_enabled;
    if(!reuse) p=begin(cmd,planar,mirror_depth);
    if(!reuse && enabled) {
        SDL_BindGPUGraphicsPipeline(p,mirror);
        const auto& visible=d.prepare_draws(uploads,entities,vp*reflection,DrawPass::Mirror,id);
        for(const auto& [e,m,deform]:visible) {
            SDL_GPUBufferBinding vb=deform?deform->binding():SDL_GPUBufferBinding{m.vertex,0};
            SDL_GPUBufferBinding ib{m.index,0};
            SDL_BindGPUVertexBuffers(p,0,&vb,1); SDL_BindGPUIndexBuffer(p,&ib,SDL_GPU_INDEXELEMENTSIZE_32BIT);
            struct {glm::mat4 vp,model; glm::vec4 wind;} transforms{vp*reflection,e.matrix,{e.wind,0,0}};
            SDL_PushGPUVertexUniformData(cmd,0,&transforms,sizeof(transforms));
            for(const auto& part:deform?deform->parts:m.parts) {
                const auto& mat=m.materials[part.material];
                if((e.material && e.material->alpha_mode=="blend") || (!e.material && mat.alpha_mode==2)) continue;
                glm::vec4 values[]={plane,e.material?glm::vec4(e.material->color,float(e.material->opacity)):mat.base_color};
                SDL_PushGPUFragmentUniformData(cmd,0,values,sizeof(values));
                SDL_GPUTextureSamplerBinding b{m.textures[mat.image].get(),m.samplers[part.material]};
                SDL_BindGPUFragmentSamplers(p,0,&b,1);
                uint64_t calls=0;
                d.mirror_triangles+=part.submit(p,vp*reflection*e.matrix,m.wind_padding(e.wind.x),1,calls);
            }
        }
    }
    if(!reuse) {
        SDL_EndGPURenderPass(p);
        mirror_vp=vp; mirror_plane=plane; mirror_time=time; mirror_enabled=enabled;
    }
    SDL_GPUTexture* input=d.depth;
    int w=width,h=height;
    if(settings.value("ssr",true)) for(auto* level:pyramid) {
        p=begin(cmd,level);
        SDL_BindGPUGraphicsPipeline(p,downsample);
        SDL_GPUTextureSamplerBinding b{input,nearest};
        glm::ivec4 size{w,h,0,0};
        SDL_PushGPUFragmentUniformData(cmd,0,&size,sizeof(size));
        SDL_BindGPUFragmentSamplers(p,0,&b,1); SDL_DrawGPUPrimitives(p,3,1,0,0); SDL_EndGPURenderPass(p);
        input=level; w=(w+1)/2; h=(h+1)/2;
    }
    if(!valid) SDL_EndGPURenderPass(begin(cmd,history[1-output]));
    p=begin(cmd,history[output]);
    SDL_BindGPUGraphicsPipeline(p,resolve);
    const auto probe=d.meshes.find("@environment:"+env.value("atlas",std::string{}));
    auto probeTex=probe==d.meshes.end()?planar:probe->second->textures[0].get();
    auto probeSampler=probe==d.meshes.end()?linear:probe->second->samplers[0];
    SDL_GPUTextureSamplerBinding inputs[]={{color,linear},{d.depth,nearest},{pyramid[0],nearest},{pyramid[1],nearest},
        {planar,linear},{history[1-output],linear},{probeTex,probeSampler}};
    SDL_BindGPUFragmentSamplers(p,0,inputs,7);
    struct Params {
        glm::mat4 inv,vp,old,local;
        glm::vec4 eye,plane,bounds,options,environment;
        Atmosphere air;
        glm::vec4 waterPeriod;
    };
    static_assert(sizeof(Params)==416 && sizeof(water.cells)==4096);
    Params data{glm::inverse(vp),vp,previous,glm::inverse(surface->matrix),glm::inverse(view)[3],plane,
        {mesh.minimum.x,mesh.minimum.z,mesh.maximum.x,mesh.maximum.z},
        {settings.value("strength",.85f),settings.value("ssr",true)?1.f:0.f,
         valid && last_id==id && glm::length(last_plane-plane)<.01f?settings.value("temporal",.75f):0.f,
         settings.value("thickness",.08f)},
        {probe==d.meshes.end()?0.f:env.value("intensity",1.f)*env.value("scale",1.f),
         probe==d.meshes.end()?0.f:probe->second->texels[0].y*7.f,settings.value("water_fresnel",false) && water.parameters.y>0?1.f:0.f,0},air,water.parameters};
    SDL_PushGPUFragmentUniformData(cmd,1,water.cells.data(),water.parameters.x>0?sizeof(water.cells):sizeof(glm::vec4));
    SDL_PushGPUFragmentUniformData(cmd,0,&data,sizeof(data)); SDL_DrawGPUPrimitives(p,3,1,0,0); SDL_EndGPURenderPass(p);
    valid=true; previous=vp; last_plane=plane; last_id=id; output=1-output; return history[1-output];
}
}
