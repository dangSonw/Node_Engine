#include "runtime.hpp"
#include "preview_patch.hpp"
#include <regex>
namespace rt {
struct SceneProject {
    Json program;
    std::filesystem::path root;
    bool playback;
    std::function<void(Ctx&)> bind,fixed;
};
struct SceneSession {
    struct Request { std::string scene,node; };
    std::shared_ptr<const SceneProject> project;
    std::optional<Request> pending;
    bool success=true;
    std::string error;
};
namespace {
void check(bool okay,const char* error) { if(!okay) throw std::runtime_error(error); }
bool has_scene(const SceneProject& p,const std::string& name) {
    return p.program.contains("scenes") ? p.program.at("scenes").contains(name) : name=="main";
}
const Json& program(const SceneProject& p,const std::string& name) {
    check(has_scene(p,name),"Unknown scene ID");
    return p.program.contains("scenes") ? p.program.at("scenes").at(name) : p.program;
}
void initialize(Ctx& c,std::shared_ptr<const SceneProject> project,const std::string& name) {
    const auto& ir=program(*project,name);
    LoadScene(c,ir.at("scene")); c.scene_name=name;
    InitializeProjectGlobals(c,project->program);
    c.scenes=std::make_shared<SceneSession>(); c.scenes->project=std::move(project);
    c.functions=ir.value("functions",Json::object()); ConfigureFlow(c,ir);
    if(c.scenes->project->bind) c.scenes->project->bind(c); else BindInterpretedEvents(c,ir);
    ConfigureFixedUpdate(c,ir,c.scenes->project->fixed);
    ConfigureGamePersistence(c,c.scenes->project->program,c.scenes->project->root);
}
}
void ConfigureSceneProject(Ctx& c,const Json& ir,const std::filesystem::path& root,bool playback,
                           std::function<void(Ctx&)> bind,std::function<void(Ctx&)> fixed) {
    check(ir.is_object() && ir.at("version").is_number_integer() && ir.at("version")==1,"Unsupported project IR version");
    std::string entry="main";
    if(ir.contains("scenes")) {
        check(ir.size()==3 && ir.contains("entry_scene") && ir.at("entry_scene").is_string() &&
              ir.at("scenes").is_object() && !ir.at("scenes").empty() && ir.at("scenes").size()<=64,"Invalid project scene library");
        entry=ir.at("entry_scene").get<std::string>();
        static const std::regex id("[A-Za-z][A-Za-z0-9_-]{0,63}");
        for(const auto& [name,p]:ir.at("scenes").items()) {
            check(std::regex_match(name,id) && p.is_object() && p.at("version").is_number_integer() && p.at("version")==1 && !p.contains("scenes"),"Invalid scene program");
            ValidateFrameEvents(p); check(p.contains("scene") && p.at("scene").is_object(),"Scene program has no scene");
        }
    } else ValidateFrameEvents(ir);
    auto project=std::make_shared<SceneProject>(SceneProject{ir,std::filesystem::canonical(root),playback,std::move(bind),std::move(fixed)});
    initialize(c,std::move(project),entry);
}

namespace {
// Literal edits also work in blocks containing already compiled hooks.
bool same_instructions(const Json& old,const Json& next) {
    if(old==next) return true;
    if(old.type()!=next.type() || old.size()!=next.size()) return false;
    if(old.is_array()) {
        for(std::size_t i=0;i<old.size();++i) if(!same_instructions(old[i],next[i])) return false;
        return true;
    }
    if(!old.is_object()) return false;
    if(old.size()==3 && old.value("op",std::string{})=="literal" && next.value("op",std::string{})=="literal")
        return old.contains("value") && next.contains("value") && old.at("type")==next.at("type");
    for(const auto& [key,value]:old.items())
        if(!next.contains(key) || !same_instructions(value,next.at(key))) return false;
    return true;
}
bool requires_binding(const Json& value) {
    if(value.is_object()) {
        const auto op=value.value("op",Json());
        if(op=="literal") return false;
        if(op=="flow" || value.contains("code")) return true;
        if(op=="action_result" && (value.value("type",Json())==23016 || value.value("type",Json())==23017)) return true;
    }
    if(value.is_structured())
        for(const auto& child:value) if(requires_binding(child)) return true;
    return false;
}
bool live_block(const Json& old,const Json& next) {
    return same_instructions(old,next) || (!requires_binding(old) && !requires_binding(next));
}

}

bool PatchPreviewProgram(Ctx& c,const Json& next,Rml::RenderInterface* renderer,SDL_Window* window) {
    if(!c.scenes || c.scenes->pending || c.game_persistence || c.scenes->project->bind) return false;
    const auto& old=c.scenes->project->program;
    if(old==next) return true;
    auto candidate=std::make_shared<SceneProject>(*c.scenes->project);
    auto& replacement=candidate->program;
    if(old.contains("scenes")!=next.contains("scenes")) return false;
    if(old.contains("scenes") && !next.at("scenes").contains(c.scene_name)) return false;
    auto& active=replacement.contains("scenes")?replacement.at("scenes").at(c.scene_name):replacement;
    const auto& incoming=next.contains("scenes")?next.at("scenes").at(c.scene_name):next;
    for(const auto key:{"start","update","late_update","quit","scene_loaded"}) {
        auto& events=active.at("events");
        if(events.contains(key) && incoming.at("events").contains(key) &&
           live_block(events.at(key),incoming.at("events").at(key)))
            events[key]=incoming.at("events").at(key);
    }
    if(active.contains("functions") && incoming.contains("functions")) {
        for(auto& [id,f]:active.at("functions").items()) {
            if(!incoming.at("functions").contains(id)) return false;
            const auto& body=incoming.at("functions").at(id).at("body");
            if(live_block(f.at("body"),body)) f["body"]=body;
        }
    }
    const auto assets=incoming.at("scene").value("ui_assets",Json::array());
    const bool layouts=active.at("scene").value("ui_assets",Json::array())!=assets;
    if(layouts) {
        if(incoming.at("scene").contains("ui_assets")) active["scene"]["ui_assets"]=assets;
        else active["scene"].erase("ui_assets");
    }
    const auto& prior_scene=CurrentSceneProgram(c).at("scene");
    const auto& next_scene=incoming.at("scene");
    const bool visuals=active.at("scene")!=next_scene;
    if(visuals) {
        // Layout replacement has its own commit. Avoid a partial mixed update.
        if(layouts) return false;
        active["scene"]=next_scene;
    }
    if(replacement!=next) return false;
    ValidateFrameEvents(incoming);
    auto functions=active.value("functions",Json::object());
    if(layouts) ReplacePreviewLayouts(c,assets,c.scenes->project->root,renderer,window);
    if(visuals && !PatchPreviewVisuals(c,prior_scene,next_scene)) return false;
    c.functions.swap(functions);
    c.scenes->project=std::move(candidate);
    return true;
}
const Json& CurrentSceneProgram(const Ctx& c) {
    check(bool(c.scenes),"Host has not configured scene management"); return program(*c.scenes->project,c.scene_name);
}
bool ChangeScene(Ctx& c,std::string name) {
    check(bool(c.scenes),"Host has not configured scene management"); auto& s=*c.scenes;
    s.success=false; s.error.clear();
    try {
        check(!c.quit_requested,"Cannot change scenes during application shutdown");
        check(!s.pending,"A scene change is already pending this frame");
        check(!GameSavePending(c),"A game save or load is already pending this frame");
        check(has_scene(*s.project,name),"Unknown scene ID");
        s.pending=SceneSession::Request{std::move(name),c.current_node}; return true;
    } catch(const std::exception& e) {s.error=e.what(); return false;}
}
bool ReloadScene(Ctx& c) {return ChangeScene(c,c.scene_name);}
std::string GetActiveScene(Ctx& c) {return c.scene_name;}
Array<std::string> GetSceneNames(Ctx& c) {
    check(bool(c.scenes),"Host has not configured scene management"); Array<std::string> result;
    if(c.scenes->project->program.contains("scenes")) for(const auto& [name,_]:c.scenes->project->program.at("scenes").items()) result.push_back(name);
    else result.push_back("main"); return result;
}
bool SceneLoadSucceeded(Ctx& c) {return c.scenes && c.scenes->success;}
std::string GetSceneError(Ctx& c) {return c.scenes ? c.scenes->error : "Host has not configured scene management";}
bool SceneChangePending(const Ctx& c) {return c.scenes && c.scenes->pending.has_value();}
void CancelSceneChange(Ctx& c) noexcept {if(c.scenes) c.scenes->pending.reset();}
bool ProcessSceneChange(Ctx& c,const std::function<void(const Ctx&)>& prepare,const std::function<void()>& commit,
                        Rml::RenderInterface* renderer,SDL_Window* window) {
    if(!SceneChangePending(c)) return false;
    auto& s=*c.scenes; const auto request=std::move(*s.pending); s.pending.reset();
    try {
        check(!c.execution_depth && !c.call_depth && c.parameters.empty(),"Scene change requires a graph boundary");
        (void)EventCheckpoint(c); (void)UiCheckpoint(c); VerifyGameResources(c);
        Ctx next; initialize(next,s.project,request.scene); next.saves=c.saves;
        next.global_variables=c.global_variables;
        InitializeProjectGlobals(next,s.project->program);
        next.logs=c.logs; next.frame=c.frame; next.time=c.time; next.dt=c.dt;
        next.real_time=c.real_time; next.real_dt=c.real_dt; next.unscaled_dt=c.unscaled_dt;
        next.time_scale=c.time_scale; next.time_frozen=c.time_frozen; next.world_paused=c.world_paused;
        next.budget=c.budget; next.remaining=c.remaining;
        PrepareAudio(next,s.project->root); PrepareSceneAudioOutput(next,c);
        PrepareAnimations(next,s.project->root); PrepareUi(next,s.project->root,renderer,window,false);
        VerifyGameResources(next); if(prepare) prepare(next);
        CommitGameCheckpoint(c,std::move(next));
    } catch(const std::exception& e) {
        c.scenes->success=false; c.scenes->error=e.what(); c.current_node=request.node;
        QueueSceneLoadFailed(c,request.scene,c.scenes->error); return false;
    }
    if(commit) commit();
    return true;
}
Json SceneSessionSnapshot(const Ctx& c) {
    if(!c.scenes) return nullptr;
    return {{"active",c.scene_name},{"success",c.scenes->success},{"error",c.scenes->error},
            {"pending",c.scenes->pending ? c.scenes->pending->scene : ""}};
}
Ctx SceneCheckpointBindings(const Ctx& c,const Json& saved) {
    check(c.scenes && saved.is_object() && saved.size()==4 && saved.at("active").is_string() &&
          saved.at("success").is_boolean() && saved.at("error").is_string() && saved.at("pending")=="",
          "Invalid saved scene session");
    const auto error=saved.at("error").get<std::string>(); check(error.size()<=65536,"Saved scene error exceeds limit");
    Ctx next; next.saves=c.saves; initialize(next,c.scenes->project,saved.at("active").get<std::string>());
    next.scenes->success=saved.at("success").get<bool>(); next.scenes->error=error; return next;
}
void PrepareSceneAudioOutput(Ctx& next,const Ctx& current) {
    if(next.scenes && next.scenes->project->playback && !AudioOutputStatus(current).at("connected").get<bool>()) EnableAudioOutput(next);
}
}
