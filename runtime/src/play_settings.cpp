#include "play_settings.hpp"
#include "atmosphere.hpp"
#include <imgui.h>
#include <algorithm>
namespace rt {
namespace {
void slider(Json& object,const char* key,const char* label,float fallback,float lo,float hi,const char* format,
            ImGuiSliderFlags flags=0) {
    float value=object.value(key,fallback);
    if(ImGui::SliderFloat(label,&value,lo,hi,format,flags|ImGuiSliderFlags_AlwaysClamp)) object[key]=value;
}
void check(Json& object,const char* key,const char* label,bool fallback) {
    bool value=object.value(key,fallback);
    if(ImGui::Checkbox(label,&value)) object[key]=value;
}
}
PlaySettings::PlaySettings(SDL_GPUDevice* gpu,SDL_Window* window,const Json& original,int cap,bool sync,double res,bool silence)
    :ImGuiLayer(gpu,window),scene(original),fps(cap),vsync(sync),muted(silence),scale(float(res)),
     saved_atmosphere(original.value("atmosphere",Json::object())) {
    auto& style=ImGui::GetStyle();
    style.FontSizeBase=16;
    style.WindowPadding={14,12};
    style.WindowRounding=8; style.FrameRounding=4;
    style.ItemSpacing={9,7};
    style.Colors[ImGuiCol_WindowBg]={.055f,.085f,.095f,.87f};
    style.Colors[ImGuiCol_TitleBgActive]={.09f,.18f,.18f,.93f};
    style.Colors[ImGuiCol_SliderGrab]={.43f,.80f,.69f,1};
    style.Colors[ImGuiCol_CheckMark]={.50f,.89f,.74f,1};
}
void PlaySettings::environment(const Ctx& ctx) {
    int preset=scene.contains("atmosphere")?AtmosphereIndex(scene.at("atmosphere"),ctx)+1:0;
    const char* items[]={"Scene lighting",AtmosphereNames[0],AtmosphereNames[1],AtmosphereNames[2],AtmosphereNames[3],
                         AtmosphereNames[4],AtmosphereNames[5],AtmosphereNames[6]};
    if(ImGui::Combo("Lighting",&preset,items,8)) {
        if(!preset) {
            saved_atmosphere=scene.at("atmosphere");
            scene.erase("atmosphere");
        } else {
            if(!scene.contains("atmosphere")) scene["atmosphere"]=saved_atmosphere;
            auto& air=scene.at("atmosphere");
            air["preset"]="Dawn";
            int offset=AtmosphereIndex(air,ctx);
            air["preset"]=AtmosphereNames[(preset-1-offset+7)%7];
        }
    }
    if(scene.contains("atmosphere")) {
        auto& air=scene.at("atmosphere");
        slider(air,"fog","Fog density",1,0,8,"%.2f");
        int seconds=int(air.value("cycle_seconds",0.));
        ImGui::BeginDisabled(preset>4);
        if(ImGui::InputInt("Day length (s)",&seconds,5,60))
            air["cycle_seconds"]=std::clamp(seconds,0,86400);
        ImGui::EndDisabled();
        ImGui::TextDisabled("0 keeps the time of day fixed.");
    }
    if(scene.contains("weather")) {
        auto& weather=scene.at("weather");
        slider(weather,"intensity","Weather intensity",1,0,1,"%.2f");
        if(weather.value("kind","")=="storm") check(weather,"lightning","Lightning flashes",false);
    }
    if(scene.contains("wind")) {
        slider(scene.at("wind"),"strength","Wind strength",.08f,0,2,"%.2f");
        slider(scene.at("wind"),"speed","Wind speed",2.4f,0,15,"%.1f");
    }
    if(scene.contains("water")) {
        auto& water=scene.at("water");
        slider(water,"amplitude","Wave height",.045f,0,1,"%.3f");
        slider(water,"ripple_detail","Ripple detail",0,0,2,"%.2f");
    }
}
void PlaySettings::quality() {
    const char* names[]={"Economy","Balanced","Natural Ultra"};
    for(int i=0;i<3;++i) {
        if(i) ImGui::SameLine();
        if(!ImGui::Button(names[i])) continue;
        const bool eco=i==0, ultra=i==2;
        scale=eco?.70f:ultra?1.5f:1.f;
        auto& post=scene["post_process"];
        post["enabled"]=true; post["fxaa"]=true; post["taa"]=ultra;
        post["bloom"]=eco?0:.04;
        post["saturation"]=ultra?.94:1.;
        auto& shadows=scene["shadows"];
        shadows["refresh_hz"]=eco?10:ultra?0:15;
        shadows["resolution"]=eco?256:ultra?1024:512;
        shadows["distance"]=eco?24.:ultra?54.:39.;
        shadows["soft_filter"]=ultra;
        if(scene.contains("lights"))
            for(auto& l:scene.at("lights")) if(l.value("kind","")=="directional") { l["casts_shadow"]=true; break; }
        if(scene.contains("lod")) {
            auto& lod=scene.at("lod");
            lod["pixel_bias"]=eco?1.65:ultra?.60:1.;
            lod["enhance_near"]=ultra;
        }
        if(scene.contains("reflections")) {
            auto& r=scene.at("reflections");
            r["enabled"]=!eco; r["planar"]=!eco; r["ssr"]=ultra;
            r["refresh_hz"]=eco?10:ultra?0:15;
            r["mirror_divisor"]=eco?4:ultra?1:2;
        }
    }
    ImGui::Separator();
    auto& shadows=scene["shadows"];
    if(shadows.is_null()) shadows=Json::object();
    const char* resolutions[]={"256","512","1024"};
    const int side=shadows.value("resolution",512);
    int index=side==256?0:side==1024?2:1;
    if(ImGui::Combo("Shadow map",&index,resolutions,3)) shadows["resolution"]=256<<index;
    slider(shadows,"distance","Shadow distance",40,2,160,"%.1f");
    check(shadows,"soft_filter","Soft cascade transitions",false);
    if(scene.contains("reflections")) {
        auto& r=scene.at("reflections");
        const char* sizes[]={"Quarter","Half","Full"};
        const int divisor=r.value("mirror_divisor",2);
        index=divisor==4?0:divisor==1?2:1;
        if(ImGui::Combo("Mirror buffer",&index,sizes,3)) r["mirror_divisor"]=4>>index;
    }
    if(scene.contains("lod")) {
        auto& lod=scene.at("lod");
        slider(lod,"pixel_bias","LOD threshold",1,.25f,3.f,"%.2fx");
        slider(lod,"hysteresis","LOD hysteresis",.08f,0,.4f,"%.2f");
        check(lod,"enhance_near","Use close-up meshes nearby",false);
    }
    ImGui::TextDisabled("Render scale   %d%%",int(std::lround(scale*100)));
}
void PlaySettings::graphics() {
    auto& post=scene["post_process"];
    if(post.is_null()) post=Json::object();
    check(post,"enabled","HDR tone mapping",false);
    ImGui::BeginDisabled(!post.value("enabled",false));
    check(post,"taa","Temporal AA",false);
    ImGui::SameLine();
    ImGui::BeginDisabled(post.value("taa",false));
    check(post,"fxaa","FXAA",true);
    ImGui::EndDisabled();
    slider(post,"exposure","Exposure (EV)",0,-4,4,"%+.2f");
    slider(post,"bloom","Bloom",.2f,0,2,"%.2f");
    ImGui::EndDisabled();
    if(scene.contains("lights"))
        for(auto& light:scene.at("lights")) if(light.value("kind","")=="directional") {
            check(light,"casts_shadow","Sun shadows",false); break;
        }
    if(scene.contains("reflections")) {
        auto& r=scene.at("reflections");
        bool planar=r.value("enabled",true) && r.value("planar",true);
        bool ssr=r.value("enabled",true) && r.value("ssr",true);
        bool changed=ImGui::Checkbox("Planar reflections",&planar);
        ImGui::SameLine(); changed|=ImGui::Checkbox("SSR",&ssr);
        if(changed) { r["planar"]=planar; r["ssr"]=ssr; r["enabled"]=planar || ssr; }
        slider(r,"strength","Reflectivity",.85f,0,1,"%.2f");
    }
    if(scene.contains("lod"))
        slider(scene.at("lod"),"radius","Detail radius",25,0,10000,"%.1f",ImGuiSliderFlags_Logarithmic);
    int percent=int(std::lround(scale*100));
    if(ImGui::SliderInt("Render scale",&percent,25,150,"%d%%",ImGuiSliderFlags_AlwaysClamp))
        scale=percent*.01f;
    if(ImGui::InputInt("FPS limit",&fps,5,30)) fps=std::clamp(fps,1,240);
    presentation_changed|=ImGui::Checkbox("VSync",&vsync);
    ImGui::SameLine(); presentation_changed|=ImGui::Checkbox("Mute audio",&muted);
}
void PlaySettings::render(const Ctx& ctx,SDL_GPUCommandBuffer* command,SDL_GPUTexture* target) {
    begin_frame();
    const auto size=ImGui::GetIO().DisplaySize;
    const float width=std::clamp(size.x-16.f,80.f,365.f);
    ImGui::SetNextWindowPos({8,8},ImGuiCond_Always);
    ImGui::SetNextWindowSizeConstraints({width,0},{width,std::max(70.f,size.y-16.f)});
    bool show=true;
    if(ImGui::Begin("Game settings",&show,ImGuiWindowFlags_AlwaysAutoResize|ImGuiWindowFlags_NoMove|
                    ImGuiWindowFlags_NoCollapse|ImGuiWindowFlags_NoSavedSettings)) {
        ImGui::PushItemWidth(std::min(185.f,width*.49f));
        if(ImGui::BeginTabBar("Controls")) {
            if(ImGui::BeginTabItem("Environment")) { environment(ctx); ImGui::EndTabItem(); }
            if(ImGui::BeginTabItem("Graphics")) { graphics(); ImGui::EndTabItem(); }
            if(ImGui::BeginTabItem("Quality")) { quality(); ImGui::EndTabItem(); }
            ImGui::EndTabBar();
        }
        ImGui::PopItemWidth();
        ImGui::Separator();
        ImGui::TextDisabled("Tab to close     %.0f FPS",ImGui::GetIO().Framerate);
    }
    ImGui::End();
    close_requested=!show;
    draw(command,target);
}
}
