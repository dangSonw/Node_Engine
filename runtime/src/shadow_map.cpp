#include "display.hpp"
#include "shadow_map.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <stdexcept>

namespace rt {
namespace {

void check(bool ok) { if(!ok) throw std::runtime_error(SDL_GetError()); }
}
ShadowMap::ShadowMap(SDL_GPUDevice* device,int resolution,bool single_tile):gpu(device),side(resolution) {
    if(side!=256 && side!=512 && side!=1024) throw std::runtime_error("Unsupported shadow resolution");
    SDL_GPUTextureCreateInfo texture{};
    texture.type=SDL_GPU_TEXTURETYPE_2D; texture.format=SDL_GPU_TEXTUREFORMAT_D32_FLOAT;
    texture.usage=SDL_GPU_TEXTUREUSAGE_DEPTH_STENCIL_TARGET | SDL_GPU_TEXTUREUSAGE_SAMPLER;
    texture.width=single_tile?side:3*side; texture.height=side; texture.num_levels=texture.layer_count_or_depth=1;
    atlas=SDL_CreateGPUTexture(gpu,&texture); check(atlas!=nullptr);
    SDL_GPUSamplerCreateInfo sampling{};
    sampling.address_mode_u=sampling.address_mode_v=sampling.address_mode_w=SDL_GPU_SAMPLERADDRESSMODE_CLAMP_TO_EDGE;
    sampler=SDL_CreateGPUSampler(gpu,&sampling); check(sampler!=nullptr);
    auto* vs=LoadDisplayShader(gpu,"Shadow.vert.spv",SDL_GPU_SHADERSTAGE_VERTEX,1);
    auto* fs=LoadDisplayShader(gpu,"Shadow.frag.spv",SDL_GPU_SHADERSTAGE_FRAGMENT,0);
    SDL_GPUVertexBufferDescription vb{}; vb.pitch=sizeof(Vertex);
    SDL_GPUVertexAttribute position{}; position.format=SDL_GPU_VERTEXELEMENTFORMAT_FLOAT3;
    SDL_GPUGraphicsPipelineCreateInfo info{};
    info.vertex_shader=vs; info.fragment_shader=fs; info.vertex_input_state={&vb,1,&position,1};
    info.primitive_type=SDL_GPU_PRIMITIVETYPE_TRIANGLELIST;
    info.depth_stencil_state.enable_depth_test=true; info.depth_stencil_state.enable_depth_write=true;
    info.depth_stencil_state.compare_op=SDL_GPU_COMPAREOP_LESS_OR_EQUAL;
    info.target_info.has_depth_stencil_target=true; info.target_info.depth_stencil_format=texture.format;
    pipeline=SDL_CreateGPUGraphicsPipeline(gpu,&info);
    SDL_ReleaseGPUShader(gpu,vs); SDL_ReleaseGPUShader(gpu,fs); check(pipeline!=nullptr);
}
void WeatherShelter::update(Display& display,SDL_GPUCommandBuffer* cmd,const std::vector<RenderEntity>& entities,
                            glm::vec3 eye,glm::vec3 fall,const std::string& water) {
    // Keep all 26 x 18 x 26 units of the particle field inside a stable tile.
    const auto center=glm::round(eye/2.f)*2.f;
    const auto direction=glm::normalize(fall);
    const glm::vec3 axis=std::abs(direction.z)>.95f?glm::vec3(1,0,0):glm::vec3(0,0,1);
    const auto view=glm::lookAtRH(center-direction*72.f,center,axis);
    const auto next=glm::orthoRH_ZO(-24.f,24.f,-24.f,24.f,.01f,96.f)*view;
    current.clear();
    for(const auto& entity:entities) {
        if(entity.sprite || entity.id==water || entity.wind.x!=0 ||
           (entity.material && entity.material->alpha_mode!="opaque")) continue;
        const auto& mesh=*display.meshes.at(entity.mesh);
        if(mesh.animation || mesh.outside_view(next*entity.matrix)) continue;
        current.push_back({&mesh,entity.matrix,entity.material.has_value()});
    }
    if(next==projection && previous==current) return;

    SDL_GPUDepthStencilTargetInfo depth{};
    depth.texture=atlas;
    depth.clear_depth=1;
    depth.load_op=SDL_GPU_LOADOP_CLEAR;
    depth.store_op=SDL_GPU_STOREOP_STORE;
    depth.stencil_load_op=SDL_GPU_LOADOP_DONT_CARE;
    depth.stencil_store_op=SDL_GPU_STOREOP_DONT_CARE;
    auto* pass=SDL_BeginGPURenderPass(cmd,nullptr,0,&depth);
    check(pass!=nullptr);
    SDL_BindGPUGraphicsPipeline(pass,pipeline);
    for(const auto& caster:current) {
        const auto& mesh=*caster.mesh;
        SDL_GPUBufferBinding vb{mesh.vertex,0},ib{mesh.index,0};
        SDL_BindGPUVertexBuffers(pass,0,&vb,1);
        SDL_BindGPUIndexBuffer(pass,&ib,SDL_GPU_INDEXELEMENTSIZE_32BIT);
        struct {glm::mat4 transform; glm::vec4 origin,wind;} data{next*caster.model,caster.model[3],{}};
        SDL_PushGPUVertexUniformData(cmd,0,&data,sizeof(data));
        for(const auto& part:mesh.parts) {
            if(!caster.opaque_override && mesh.materials[part.material].alpha_mode!=0) continue;
            uint64_t calls=0;
            display.shadow_triangles+=part.submit(pass,data.transform,{},1,calls);
        }
    }
    SDL_EndGPURenderPass(pass);
    projection=next;
    previous.swap(current);
}
ShadowMap::~ShadowMap() {
    if(pipeline) SDL_ReleaseGPUGraphicsPipeline(gpu,pipeline);
    if(atlas) SDL_ReleaseGPUTexture(gpu,atlas);
    if(sampler) SDL_ReleaseGPUSampler(gpu,sampler);
}
void ShadowMap::render(Display& display,AnimationUploads& uploads,SDL_GPUCommandBuffer* cmd,const std::vector<RenderEntity>& entities,
                       glm::mat4 view,glm::mat4 projection,glm::vec3 direction,float range,ShadowUniforms& data,double time,int refresh_hz) {
    if(refresh_hz>0 && time>cache_time && time-cache_time<1./refresh_hz && view==cache_view &&
       projection==cache_projection && direction==cache_light && range==cache_range && data.splits.w==cached.splits.w) {
        std::copy_n(cached.matrices,3,data.matrices);
        data.splits=cached.splits; data.view_depth=cached.view_depth; data.settings.y=cached.settings.y;
        return;
    }
    const auto inv=glm::inverse(view);
    const auto unproject=glm::inverse(projection);
    auto plane=[&](float x,float y,float z) {
        auto p=unproject*glm::vec4(x,y,z,1);
        return glm::vec3(p)/p.w;
    };
    const float near_z=std::max(.001f,-plane(0,0,0).z);
    const float far_z=std::max(near_z+.01f,std::min(range,-plane(0,0,1).z));
    data.view_depth=-glm::transpose(view)[2];
    data.settings.y=1.f/side;
    SDL_GPUDepthStencilTargetInfo depth{}; depth.texture=atlas;
    depth.clear_depth=1; depth.load_op=SDL_GPU_LOADOP_CLEAR; depth.store_op=SDL_GPU_STOREOP_STORE;
    depth.stencil_load_op=SDL_GPU_LOADOP_DONT_CARE; depth.stencil_store_op=SDL_GPU_STOREOP_DONT_CARE;
    auto* pass=SDL_BeginGPURenderPass(cmd,nullptr,0,&depth); check(pass!=nullptr);
    SDL_BindGPUGraphicsPipeline(pass,pipeline);
    float start=near_z;
    for(int c=0;c<3;++c) {
        float t=float(c+1)/3;
        float end=glm::mix(near_z+(far_z-near_z)*t,near_z*std::pow(far_z/near_z,t),.6f);
        data.splits[c]=end;
        glm::vec3 corners[8],center(0);
        int n=0;
        for(float distance:{start,end}) for(float x:{-1.f,1.f}) for(float y:{-1.f,1.f}) {
            auto a=plane(x,y,0), b=plane(x,y,.95f);
            auto p=a+(b-a)*((-distance-a.z)/(b.z-a.z));
            corners[n]=glm::vec3(inv*glm::vec4(p,1)); center+=corners[n++];
        }
        center/=8.f;
        float radius=.01f;
        for(auto p:corners) radius=std::max(radius,glm::distance(p,center));
        radius=std::ceil(radius*16)/16;
        auto axis=std::abs(direction.y)>.95f?glm::vec3(1,0,0):glm::vec3(0,1,0);
        auto light=glm::lookAtRH(center+direction*(radius+range),center,axis);
        auto ortho=glm::orthoRH_ZO(-radius,radius,-radius,radius,.01f,2*(radius+range));
        data.matrices[c]=ortho*light;
        // Anchor the cascade to shadow texels to keep still objects stable during a camera pan.
        const auto origin=glm::vec2(data.matrices[c][3])*float(side)*.5f;
        const auto offset=(glm::round(origin)-origin)*(2.f/side);
        data.matrices[c][3].x+=offset.x;
        data.matrices[c][3].y+=offset.y;
        SDL_GPUViewport viewport{float(c*side),0,float(side),float(side),0,1};
        SDL_Rect scissor{c*side,0,side,side};
        SDL_SetGPUViewport(pass,&viewport); SDL_SetGPUScissor(pass,&scissor);
        const auto& visible=display.prepare_draws(uploads,entities,data.matrices[c],DrawPass::Shadow);
        for(const auto& [entity,mesh,deformation]:visible) {
            SDL_GPUBufferBinding vb=deformation?deformation->binding():SDL_GPUBufferBinding{mesh.vertex,0};
            SDL_GPUBufferBinding ib{mesh.index,0};
            SDL_BindGPUVertexBuffers(pass,0,&vb,1); SDL_BindGPUIndexBuffer(pass,&ib,SDL_GPU_INDEXELEMENTSIZE_32BIT);
            struct {glm::mat4 m; glm::vec4 origin,wind;} matrix{
                data.matrices[c]*entity.matrix,entity.matrix[3],{entity.wind,0,0}};
            SDL_PushGPUVertexUniformData(cmd,0,&matrix,sizeof(matrix));
            for(const auto& part:deformation?deformation->parts:mesh.parts)
                if(entity.material || mesh.materials[part.material].alpha_mode!=2) {
                    uint64_t calls=0;
                    display.shadow_triangles+=part.submit(pass,matrix.m,mesh.wind_padding(entity.wind.x),1,calls);
                }
        }
        start=data.splits.w>0?glm::mix(c==0?near_z:data.splits[c-1],end,.9f):end;
    }
    SDL_EndGPURenderPass(pass);
    cache_time=time; cache_view=view; cache_projection=projection; cache_light=direction; cache_range=range;
    cached=data;
}
}
