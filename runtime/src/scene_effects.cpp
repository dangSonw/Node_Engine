#include "display.hpp"
#include "scene_effects.hpp"
#include "weather.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <algorithm>
#include <array>
#include <cmath>
#include <set>

namespace rt {
namespace {
struct Quad {glm::vec4 a,b,color,style;};
struct SpriteDraw {Quad quad; const GpuMesh* sheet=nullptr;};

// The frame clock is per particle. No FPS means one pass over its lifetime.
struct ParticleSheet {
    const GpuMesh* mesh=nullptr;
    glm::ivec2 grid{1};
    float fps=0;

    glm::vec4 rectangle(float age,float fraction) const {
        if(!mesh) return glm::vec4(0);
        const int frames=grid.x*grid.y;
        const int index=fps>0 ? int(age*fps)%frames : std::min(int(fraction*frames),frames-1);
        const glm::vec2 cell=1.f/glm::vec2(grid);
        const glm::vec2 start=glm::vec2(index%grid.x,index/grid.x)*cell;
        const auto texel=mesh->texels.at(0);
        return {start+.5f*texel,cell-texel};
    }
};

struct RadialField {
    glm::vec3 center{0};
    float radius=0,strength=0;

    explicit RadialField(const Json& effect) {
        auto field=effect.find("field");
        if(field==effect.end()) return;
        center={field->at(0).get<float>(),field->at(1).get<float>(),field->at(2).get<float>()};
        radius=field->at(3).get<float>();
        strength=field->at(4).get<float>();
    }
    glm::vec3 acceleration(glm::vec3 position) const {
        const auto delta=center-position;
        const float distance=glm::length(delta);
        if(distance>=radius || distance<=1e-6f) return glm::vec3(0);
        return delta*(strength*(1-distance/radius)/distance);
    }
};
void check(bool value){if(!value) throw std::runtime_error(SDL_GetError());}
float noise(uint32_t n) {
    n^=n>>16; n*=0x7feb352du; n^=n>>15; n*=0x846ca68bu; n^=n>>16;
    return float(n>>8)/16777216.f;
}
// Read the profile once per emitter, outside the particle loop.
struct LifeCurve {
    std::array<float,16> values{};
    size_t segments=0;

    LifeCurve(const Json& effect,const char* key) {
        auto curve=effect.find(key);
        if(curve==effect.end() || !curve->is_array() || curve->size()<2 || curve->size()>values.size()) return;
        segments=curve->size()-1;
        for(size_t i=0;i<=segments;++i) values[i]=(*curve)[i].get<float>();
    }
    float sample(float fraction,float fallback) const {
        if(!segments) return fallback;
        const float t=std::clamp(fraction,0.f,1.f)*float(segments);
        const size_t i=std::min(size_t(t),segments-1);
        return std::lerp(values[i],values[i+1],t-float(i));
    }
};

// Solve the first downward crossing analytically so a long frame cannot skip
// the floor. The second contact settles the particle. Horizontal drift continues.
float heightAboveFloor(float height,float velocity,float acceleration,float age,float bounce) {
    height=std::max(height,0.f);
    const float freeHeight=height+(velocity+.5f*acceleration*age)*age;
    if(!bounce) return std::max(freeHeight,0.f);
    const float discriminant=velocity*velocity-2*acceleration*height;
    if(discriminant<=0 || (velocity>=0 && acceleration>=0)) return std::max(freeHeight,0.f);
    const float impactSpeed=std::sqrt(discriminant);
    const float hit=velocity<0 ? 2*height/(impactSpeed-velocity) : (impactSpeed+velocity)/(-acceleration);
    if(age<hit) return std::max(freeHeight,0.f);
    const float elapsed=age-hit;
    return std::max(0.f,(bounce*impactSpeed+.5f*acceleration*elapsed)*elapsed);
}

SDL_GPUGraphicsPipeline* make(SDL_GPUDevice* gpu,SDL_GPUTextureFormat format,const char* vertex,bool volume=false) {
    auto* vs=LoadDisplayShader(gpu,vertex,SDL_GPU_SHADERSTAGE_VERTEX,volume?0:1);
    auto* fs=LoadDisplayShader(gpu,volume?"EffectVolume.frag.spv":"EffectSprite.frag.spv",SDL_GPU_SHADERSTAGE_FRAGMENT,1,volume?1:3);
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
    std::vector<SpriteDraw> quads;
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
                quads.push_back({{{emitter.trail[j-1].p,radius},{emitter.trail[j].p,0},tint2,{1,softness,0,0}}});
            }
        } else {
            std::erase_if(emitter.particles,[&](const auto& p){return now-p.born>=life;});
            emitter.carry+=dt*fx.value("rate",24.f);
            const bool starting=emitter.previous<0;
            const int count=starting ? fx.value("burst",0) : int(emitter.carry);
            if(!starting) emitter.carry-=count;
            const uint32_t seed=fx.value("seed",42u);
            for(int j=0;j<count && emitter.particles.size()<512;++j) {
                uint32_t n=emitter.sequence++*3+seed;
                glm::vec3 v{(noise(n)-.5f)*speed,(.5f+noise(n+1))*speed,(noise(n+2)-.5f)*speed};
                float t=starting ? 1.f : float(j+1)/count;
                emitter.particles.push_back({glm::mix(emitter.last_position,center,t),glm::mat3(model)*v,now-(1-t)*dt});
            }
            glm::vec3 acceleration{0,-fx.value("gravity",1.f),0};
            if(auto a=fx.find("acceleration");a!=fx.end())
                acceleration+=glm::vec3((*a)[0].get<float>(),(*a)[1].get<float>(),(*a)[2].get<float>());
            const LifeCurve sizeCurve(fx,"size_curve"),opacityCurve(fx,"opacity_curve");
            const bool hasFloor=fx.contains("floor_y");
            const float floorY=fx.value("floor_y",0.f),bounce=fx.value("bounce",0.f);
            ParticleSheet sheet;
            if(auto atlas=fx.find("sheet");atlas!=fx.end()) {
                // SpriteAssets returns a JSON copy. Cache grid sizes once per scene.
                if(sprite_grids.empty()) {
                    for(const auto& asset:SpriteAssets(ctx))
                        sprite_grids.emplace(asset.at("id").get<std::string>(),
                            glm::ivec2(asset.at("columns").get<int>(),asset.at("rows").get<int>()));
                }
                const auto key=atlas->get<std::string>();
                sheet={d.meshes.at("@sprite:"+key).get(),sprite_grids.at(key),fx.value("fps",0.f)};
            }
            const RadialField field(fx);
            for(auto& p:emitter.particles) {
                float age=float(now-p.born),fraction=age/life;
                glm::vec3 position;
                if(field.strength) {
                    // Only integrate the portion of this frame after birth.
                    // Bound the work to 30 substeps even after a long stall.
                    const float elapsed=std::min(age,float(dt));
                    const int steps=std::clamp(int(std::ceil(elapsed*120)),1,30);
                    const float step=elapsed/steps;
                    for(int i=0;i<steps && step>0;++i) {
                        const auto force=acceleration+field.acceleration(p.p);
                        p.p+=(p.v+.5f*force*step)*step;
                        p.v+=force*step;
                        if(hasFloor && p.p.y<floorY) {
                            p.p.y=floorY;
                            if(p.v.y<0) {
                                p.v.y=p.bounced ? 0.f : -p.v.y*bounce;
                                p.bounced=true;
                            }
                        }
                    }
                    position=p.p;
                    if(hasFloor) position.y=std::max(position.y,floorY);
                } else {
                    position=p.p+p.v*age+.5f*acceleration*age*age;
                    if(hasFloor) position.y=floorY+heightAboveFloor(p.p.y-floorY,p.v.y,acceleration.y,age,bounce);
                }
                auto tint2=tint;
                tint2.a*=opacityCurve.sample(fraction,1-fraction);
                const float size=radius*sizeCurve.sample(fraction,.6f+.6f*fraction);
                if(size>0 && tint2.a>0) {
                    const glm::vec4 style{sheet.mesh ? -1.f : 0.f,softness,0,0};
                    quads.push_back({{{position,size},sheet.rectangle(age,fraction),tint2,style},sheet.mesh});
                }
            }
        }
        emitter.previous=now; emitter.last_position=center;
    }
    std::erase_if(emitters,[&](const auto& i){return !alive.contains(i.first);});
    std::stable_sort(quads.begin(),quads.end(),[&](const SpriteDraw& a,const SpriteDraw& b){
        return (view*glm::vec4(glm::vec3(a.quad.a),1)).z<(view*glm::vec4(glm::vec3(b.quad.a),1)).z;
    });
    struct SpriteFrame { Frame frame; glm::mat4 shelter; };
    SpriteFrame sprite_frame{frame,glm::mat4(0)};
    SDL_GPUTextureSamplerBinding textures[3]={z,z,z};
    if(!quads.empty()) {
        SDL_BindGPUGraphicsPipeline(pass,sprites);
        SDL_PushGPUFragmentUniformData(cmd,0,&sprite_frame,sizeof(sprite_frame));
    }
    struct Batch {glm::mat4 vp; glm::vec4 right,up,eye; Quad quads[48];};
    Batch batch{vp,camera[0],camera[1],camera[3],{}};
    // Keep depth order across different sheets, trails and procedural dots.
    for(size_t i=0;i<quads.size();){
        const auto* sheet=quads[i].sheet;
        textures[2]=sheet ? SDL_GPUTextureSamplerBinding{sheet->textures.at(0).get(),sheet->samplers.at(0)} : z;
        SDL_BindGPUFragmentSamplers(pass,0,textures,3);
        size_t count=0;
        while(i<quads.size() && count<48 && quads[i].sheet==sheet)
            batch.quads[count++]=quads[i++].quad;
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
        textures[2]=z;
        SDL_BindGPUFragmentSamplers(pass,0,textures,3);
        SDL_PushGPUFragmentUniformData(cmd,0,&sprite_frame,sizeof(sprite_frame));
        SDL_PushGPUVertexUniformData(cmd,0,&data,sizeof(data));
        SDL_DrawGPUPrimitives(pass,6,weather.particles,0,0);
    }
    SDL_EndGPURenderPass(pass);
}
}
