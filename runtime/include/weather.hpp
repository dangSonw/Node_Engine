#pragma once
#include "atmosphere.hpp"
#include "surface_weather.hpp"
#include <algorithm>
#include <cmath>

namespace rt {
struct WeatherPreset {
    const char* name;
    float wind_x, wind_z, fall_speed, radius, opacity;
    float overcast, fog, wetness, snow;
};

inline constexpr WeatherPreset WeatherPresets[] = {
    // Wind and fall speed in world units per second, radius in world units.
    {"drizzle",  .8f, 0,  6,   .005f, .22f, .48f, .004f, .36f, 0},
    {"rain",       2, 0, 14,   .008f, .33f, .73f, .009f, .78f, 0},
    {"storm",      9, 2, 21,   .009f, .39f, 1,    .021f, 1,    0},
    {"snow",     .7f, 0,  1.4f,.024f, .83f, .68f, .011f, 0,    .6f},
    {"blizzard",   7, 2,  2.8f,.034f, .92f, .93f, .051f, 0,    1},
    {"dust",       6, 1,   .4f,.038f, .28f, .71f, .044f, 0,    0},
    {"fog",        1, 0,   0,  0,     0,    .56f, .085f, 0,    0},
};

inline const WeatherPreset& WeatherProfile(const Json& config) {
    const auto& name=config.at("kind").get_ref<const std::string&>();
    for(const auto& profile:WeatherPresets)
        if(name==profile.name) return profile;
    throw std::runtime_error("Unknown weather preset");
}

inline void ValidateWeather(const Json& config) {
    const auto& profile=WeatherProfile(config);
    auto check=[&](const char* key,double low,double high,bool integer=false) {
        auto value=config.find(key);
        if(value==config.end()) return;
        if(!value->is_number() || (integer && !value->is_number_integer()) ||
           !std::isfinite(value->get<double>()) || *value<low || *value>high)
            throw std::runtime_error(std::string("Invalid weather ")+key);
    };
    check("intensity",0,1);
    check("surface",0,1);
    check("friction_multiplier",0,2);
    check("dry_seconds",0,86400);
    check("wind_x",-40,40);
    check("wind_z",-40,40);
    check("particles",0,32768,true);
    check("seed",0,1000000,true);
    if(config.value("lightning",false) && std::string_view(profile.name)!="storm")
        throw std::runtime_error("Lightning requires storm weather");
}

struct Weather {
    SurfaceLevels levels;
    glm::vec4 sky{};       // Cloud cover, lightning, horizontal wind
    glm::vec4 storm{};     // Seed, strike index, intensity, reserved
    glm::vec4 surface{};   // Wetness, snow, game time, seed
    glm::vec4 motion{};    // Fall speed, radius, particle type, gust displacement
    glm::vec4 tint{};
    unsigned particles=0;
    float gust=0;
    float backdrop=0;
};

inline float WeatherIntensity(const Json& config,const Ctx& ctx) {
    double amount=config.value("intensity",1.);
    if(config.contains("intensity_variable")) {
        auto it=ctx.variables.find(config.at("intensity_variable").get_ref<const std::string&>());
        if(it==ctx.variables.end()) return 0;
        if(auto number=std::get_if<double>(&it->second)) amount*=*number;
        else if(auto integer=std::get_if<std::int64_t>(&it->second)) amount*=double(*integer);
        else return 0;
    }
    return std::isfinite(amount)?float(std::clamp(amount,0.,1.)):0.f;
}

void AdvanceSurfaceWeather(Ctx&);
SurfaceLevels SceneSurfaceLevels(const Json&,const Ctx&,float intensity);
void SaveSurfaceWeather(const Ctx&,Json& clock);
void RestoreSurfaceWeather(Ctx&,const Json& clock);

inline Weather SceneWeather(const Json& config,const Ctx& ctx,Atmosphere& air) {
    Weather weather;
    const auto& profile=WeatherProfile(config);
    const float intensity=WeatherIntensity(config,ctx);
    weather.levels=SceneSurfaceLevels(config,ctx,intensity);
    const float surface=float(weather.levels.maximum());
    if(intensity<=0 && surface<=0) return weather;
    const float seed=config.value("seed",42.f);
    const float time=float(ctx.time);
    const float cover=profile.overcast*intensity;
    const float wind_x=config.value("wind_x",profile.wind_x);
    const float wind_z=config.value("wind_z",profile.wind_z);
    const float phase=std::fmod(seed,97.f)*.35f;
    // Integrate a sinusoidal gust analytically so seeking and replay need no particle state.
    const float drift=.32f*std::sin(.81f*time+phase)+.1f*std::sin(1.47f*time);
    weather.gust=std::min(1.f,std::hypot(wind_x,wind_z)*.065f)*intensity*(1+drift);
    const float period=5.8f+std::fmod(seed,11.f)*.31f;
    const float strike=(time+.6f)/period;
    float flash=0;
    if(config.value("lightning",false)) {
        const float age=std::fmod(time+.6f,period);
        if(age<.7f) flash=intensity*(std::exp(-age*13.f)+.48f*std::exp(-std::abs(age-.18f)*28.f));
    }
    weather.sky={cover,flash,wind_x,wind_z};
    weather.storm={seed,std::floor(strike),intensity,0};
    // Negative ring time keeps residual wetness without fresh raindrop impacts.
    weather.surface={profile.wetness>0?surface:0,profile.snow>0?surface:0,intensity>0?time:-1.f,seed};
    const bool dust=std::string_view(profile.name)=="dust";
    const bool snow=profile.snow>0;
    if(profile.radius>0) {
        weather.particles=unsigned(config.value("particles",8192u)*intensity);
        weather.motion={profile.fall_speed,profile.radius,dust?2.f:(snow?1.f:0.f),drift};
        const auto rgb=dust?glm::vec3(.78f,.51f,.28f):(snow?glm::vec3(.96f,.98f,1):glm::vec3(.64f,.78f,.92f));
        weather.tint={rgb*(1+flash),profile.opacity};
    }
    if(intensity<=0) return weather;
    if(air.sun.w<=0) {
        static const Json day={{"preset","Day"}};
        air=SceneAtmosphere(day,ctx);
        weather.backdrop=glm::smoothstep(0.f,1.f,intensity);
        air.horizon.w*=weather.backdrop;
    }
    const float light=.36f+.64f*air.zenith.w;
    const glm::vec3 haze=dust?glm::vec3(.66f,.43f,.24f):(snow?glm::vec3(.68f,.75f,.82f):glm::vec3(.39f,.46f,.53f));
    air.horizon=glm::vec4(glm::mix(glm::vec3(air.horizon),haze*light,cover)+flash*.44f,air.horizon.w+profile.fog*intensity);
    air.zenith=glm::vec4(glm::mix(glm::vec3(air.zenith),haze*light*.4f,cover)+flash*.64f,air.zenith.w*(1-.38f*cover)+flash);
    air.sun.w=air.sun.w*(1-.87f*cover)+flash*3.f;
    air.direction.w*=1-cover;
    return weather;
}
}
