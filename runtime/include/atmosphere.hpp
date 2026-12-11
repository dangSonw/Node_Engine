#pragma once
#include "runtime.hpp"

namespace rt {
// RGB values are linear radiance. The fourth lanes hold density, ambient
// intensity, sun intensity and star visibility, respectively.
struct Atmosphere {
    glm::vec4 horizon{}, zenith{}, sun{}, direction{};
};
inline constexpr const char* AtmosphereNames[]={"Dawn","Day","Sunset","Night","Fantasy","Dark fantasy","Mystic"};
inline int AtmosphereIndex(const Json& config,const Ctx& ctx) {
    const auto name=config.value("preset",std::string("Dawn"));
    int index=0;
    while(index<6 && name!=AtmosphereNames[index]) ++index;
    auto it=ctx.variables.find(config.value("step_variable",std::string{}));
    if(it!=ctx.variables.end())
        if(auto n=std::get_if<double>(&it->second);n && std::isfinite(*n))
            index=(index+int(std::fmod(std::abs(*n),7.)))%7;
    return index;
}
inline Atmosphere SceneAtmosphere(const Json& config,const Ctx& ctx) {
    if(config.empty()) return {};
    static const Atmosphere profiles[]={
        {{.82,.60,.43,.012},{.12,.34,.58,.83},{1,.70,.44,3.1},{.345,.225,-1,0}},
        {{.63,.80,.94,.007},{.07,.31,.65,1},{1,.95,.82,3.4},{-.34,.91,-.42,0}},
        {{.90,.38,.24,.019},{.16,.12,.36,.56},{1,.44,.20,3.8},{-.46,.14,-1,0}},
        {{.025,.046,.093,.018},{.003,.009,.032,.20},{.37,.56,1,.72},{.39,.53,-1,1}},
        {{.75,.39,.69,.023},{.13,.25,.60,.72},{1,.71,.91,2.8},{-.19,.32,-1,.22}},
        {{.17,.052,.064,.038},{.022,.014,.048,.27},{.99,.27,.17,1.5},{.51,.14,-1,.48}},
        {{.19,.47,.48,.043},{.043,.09,.25,.54},{.60,.94,.86,1.8},{-.24,.40,-1,.35}}
    };
    const auto index=AtmosphereIndex(config,ctx);
    auto result=profiles[index];
    const double period=config.value("cycle_seconds",0.);
    if(period>0 && index<4) {
        const double phase=std::fmod(std::max(0.,ctx.time)*4/period+index,4.);
        auto a=profiles[int(phase)], b=profiles[(int(phase)+1)%4];
        const float t=glm::smoothstep(0.f,1.f,float(phase-int(phase)));
        result={glm::mix(a.horizon,b.horizon,t),glm::mix(a.zenith,b.zenith,t),
                glm::mix(a.sun,b.sun,t),glm::mix(a.direction,b.direction,t)};
    }
    result.direction=glm::vec4(glm::normalize(glm::vec3(result.direction)),result.direction.w);
    result.horizon.w*=config.value("fog",1.f);
    return result;
}
}
