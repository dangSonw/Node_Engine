#include "display.hpp"
#include "scene_effects.hpp"
#include "weather.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <set>

namespace rt {
namespace {
struct Quad {glm::vec4 a,b,color,style;};
void check(bool value){if(!value) throw std::runtime_error(SDL_GetError());}
float noise(uint32_t n) {
    n^=n>>16; n*=0x7feb352du; n^=n>>15; n*=0x846ca68bu; n^=n>>16;
    return float(n>>8)/16777216.f;
}
SDL_GPUGraphicsPipeline* make(SDL_GPUDevice* gpu,SDL_GPUTextureFormat format,const char* vertex,bool volume=false) {
    auto* vs=LoadDisplayShader(gpu,vertex,SDL_GPU_SHADERSTAGE_VERTEX,volume?0:1);
    auto* fs=LoadDisplayShader(gpu,volume?"EffectVolume.frag.spv":"EffectSprite.frag.spv",SDL_GPU_SHADERSTAGE_FRAGMENT,1,volume?1:2);
    SDL_GPUColorTargetDescription target{}; target.format=format;
    auto& b=target.blend_state;
    b.enable_blend=true; b.src_color_blendfactor=SDL_GPU_BLENDFACTOR_SRC_ALPHA;
    b.dst_color_blendfactor=SDL_GPU_BLENDFACTOR_ONE_MINUS_SRC_ALPHA;
    b.src_alpha_blendfactor=SDL_GPU_BLENDFACTOR_ONE; b.dst_alpha_blendfactor=SDL_GPU_BLENDFACTOR_ONE_MINUS_SRC_ALPHA;
    b.color_blend_op=b.alpha_blend_op=SDL_GPU_BLENDOP_ADD;
    SDL_GPUGraphicsPipelineCreateInfo info{};
    info.vertex_shader=vs; info.fragment_shader=fs; info.primitive_type=SDL_GPU_PRIMITIVETYPE_TRIANGLELIST;
    info.target_info.num_color_targets=1; info.target_info.color_target_descriptions=&target;
    auto* p=SDL_CreateGPUGraphicsPipeline(gpu,&info);
    SDL_ReleaseGPUShader(gpu,vs); SDL_ReleaseGPUShader(gpu,fs); check(p!=nullptr); return p;
}
}
SceneEffects::SceneEffects(SDL_GPUDevice* device,SDL_GPUTextureFormat target):gpu(device),format(target) {
    sprites=make(gpu,format,"EffectSprite.vert.spv");
    volume=make(gpu,format,"UiComposite.vert.spv",true);
    SDL_GPUSamplerCreateInfo s{};
    s.address_mode_u=s.address_mode_v=s.address_mode_w=SDL_GPU_SAMPLERADDRESSMODE_CLAMP_TO_EDGE;
    nearest=SDL_CreateGPUSampler(gpu,&s); check(nearest!=nullptr);
}
SceneEffects::~SceneEffects(){
    if(precipitation) SDL_ReleaseGPUGraphicsPipeline(gpu,precipitation);
    SDL_ReleaseGPUGraphicsPipeline(gpu,sprites); SDL_ReleaseGPUGraphicsPipeline(gpu,volume); SDL_ReleaseGPUSampler(gpu,nearest);
}
void SceneEffects::render(Display& d,SDL_GPUCommandBuffer* cmd,SDL_GPUTexture* color,const Json& effects,const Weather& weather,Ctx& ctx,
                          glm::mat4 view,glm::mat4 projection) {
    if(weather.particles && !precipitation)
        precipitation=make(gpu,format,"Weather.vert.spv");
    SDL_GPUColorTargetInfo dest{}; dest.texture=color; dest.load_op=SDL_GPU_LOADOP_LOAD;dest.store_op=SDL_GPU_STOREOP_STORE;
    auto* pass=SDL_BeginGPURenderPass(cmd,&dest,1,nullptr);check(pass!=nullptr);
    SDL_GPUTextureSamplerBinding z{d.depth,nearest};
    auto camera=glm::inverse(view);
    auto vp=projection*view;
    struct Frame {glm::mat4 inverse;glm::vec4 dimensions;};
    Frame frame{glm::inverse(vp),{float(d.scene_width),float(d.scene_height),0,0}};
    std::vector<Quad> quads;
    std::set<std::string> alive;
    for(const auto& fx:effects) {
        std::string id=fx.at("id"),kind=fx.at("kind");
        EntityRef anchor{fx.at("entity").get<std::string>()};
        if(!EntityExists(ctx,anchor)|| !IsEntityActive(ctx,anchor)) continue;
        auto model=glm::mat4(GetWorldMatrix(ctx,anchor));
        const float radius=fx.value("radius",.3f),life=fx.value("lifetime",1.5f),speed=fx.value("speed",2.f);
        const float softness=fx.value("softness",.3f);
        const auto rgb=fx.value("color",Json::array({1,.48,.12}));
        glm::vec4 tint{rgb[0].get<float>(),rgb[1].get<float>(),rgb[2].get<float>(),fx.value("opacity",.75f)};
        glm::vec3 center(model[3]);
        if(kind=="fog" || kind=="decal") {
            if(std::abs(glm::determinant(model))<1e-8f) continue;
            glm::mat4 box=glm::scale(model,glm::vec3(radius));
            struct Volume {Frame frame;glm::mat4 local;glm::vec4 eye,tint,settings;};
            Volume data{frame,glm::inverse(box),camera[3],tint,{kind=="fog"?1.f:0.f,fx.value("density",1.f),0,0}};
            SDL_BindGPUGraphicsPipeline(pass,volume); SDL_BindGPUFragmentSamplers(pass,0,&z,1);
            SDL_PushGPUFragmentUniformData(cmd,0,&data,sizeof(data)); SDL_DrawGPUPrimitives(pass,3,1,0,0);
            continue;
        }
        alive.insert(id);
        auto& emitter=emitters[id];
        const double now=ctx.time;
        if(now<emitter.previous) emitter=Emitter{};
        const double dt=emitter.previous<0?0:std::min(.25,now-emitter.previous);
        if(kind=="trail") {
            while(!emitter.trail.empty() && now-emitter.trail.front().born>life) emitter.trail.pop_front();
            if(emitter.trail.empty() || glm::distance(center,emitter.trail.back().p)>.01f) {
                if(emitter.trail.size()==256) emitter.trail.pop_front();
                emitter.trail.push_back({center,now});
            }
            for(size_t j=1;j<emitter.trail.size();++j) {
                auto tint2=tint; tint2.a*=1.f-float(now-emitter.trail[j].born)/life;
                quads.push_back({{emitter.trail[j-1].p,radius},{emitter.trail[j].p,0},tint2,{1,softness,0,0}});
            }
        } else {
            std::erase_if(emitter.particles,[&](const auto& p){return now-p.born>=life;});
            emitter.carry+=dt*fx.value("rate",24.f);
            int count=int(emitter.carry); emitter.carry-=count;
            for(int j=0;j<count && emitter.particles.size()<512;++j) {
                uint32_t n=emitter.sequence++*3+fx.value("seed",42u);
                glm::vec3 v{(noise(n)-.5f)*speed,(.5f+noise(n+1))*speed,(noise(n+2)-.5f)*speed};
                float t=float(j+1)/count;
                emitter.particles.push_back({glm::mix(emitter.last_position,center,t),glm::mat3(model)*v,now-(1-t)*dt});
            }
            for(const auto& p:emitter.particles) {
                float age=float(now-p.born),fraction=age/life;
                glm::vec3 position=p.p+p.v*age+glm::vec3(0,-.5f*fx.value("gravity",1.f)*age*age,0);
                auto tint2=tint; tint2.a*=1-fraction;
                quads.push_back({{position,radius*(.6f+.6f*fraction)},{0,0,0,0},tint2,{0,softness,0,0}});
            }
        }
        emitter.previous=now; emitter.last_position=center;
    }
    std::erase_if(emitters,[&](const auto& i){return !alive.contains(i.first);});
    std::stable_sort(quads.begin(),quads.end(),[&](const Quad& a,const Quad& b){
        return (view*glm::vec4(glm::vec3(a.a),1)).z<(view*glm::vec4(glm::vec3(b.a),1)).z;
    });
    struct SpriteFrame { Frame frame; glm::mat4 shelter; };
    SpriteFrame sprite_frame{frame,glm::mat4(0)};
    SDL_GPUTextureSamplerBinding textures[2]={z,z};
    if(!quads.empty()) {
        SDL_BindGPUGraphicsPipeline(pass,sprites);
        SDL_BindGPUFragmentSamplers(pass,0,textures,2);
        SDL_PushGPUFragmentUniformData(cmd,0,&sprite_frame,sizeof(sprite_frame));
    }
    struct Batch {glm::mat4 vp; glm::vec4 right,up,eye; Quad quads[48];};
    Batch batch{vp,camera[0],camera[1],camera[3],{}};
    for(size_t i=0;i<quads.size();i+=48){
        auto count=std::min<size_t>(48,quads.size()-i);
        std::copy_n(quads.begin()+i,count,batch.quads);
        SDL_PushGPUVertexUniformData(cmd,0,&batch,offsetof(Batch,quads)+count*sizeof(Quad));
        SDL_DrawGPUPrimitives(pass,6,Uint32(count),0,0);
    }
    if(weather.particles) {
        struct Precipitation {
            glm::mat4 vp;
            glm::vec4 right,up,eye,field,motion,tint;
        };
        Precipitation data{vp,camera[0],camera[1],camera[3],
            {float(ctx.time),weather.storm.x,weather.sky.z,weather.sky.w},weather.motion,weather.tint};
        SDL_BindGPUGraphicsPipeline(pass,precipitation);
        if(d.shelter) {
            textures[1]={d.shelter->atlas,d.shelter->sampler};
            sprite_frame.frame.dimensions.z=1;
            sprite_frame.shelter=d.shelter->projection;
        }
        SDL_BindGPUFragmentSamplers(pass,0,textures,2);
        SDL_PushGPUFragmentUniformData(cmd,0,&sprite_frame,sizeof(sprite_frame));
        SDL_PushGPUVertexUniformData(cmd,0,&data,sizeof(data));
        SDL_DrawGPUPrimitives(pass,6,weather.particles,0,0);
    }
    SDL_EndGPURenderPass(pass);
}
}
