#include "runtime.hpp"
#include "ui_session.hpp"
#include <SDL3/SDL_main.h>
#include <fstream>
#include <iostream>
#include <filesystem>
#ifdef NODE_ENGINE_NODE_CODE
void RegisterEmbeddedNodeCode();
#endif
#ifdef NODE_ENGINE_COMPILED
void OnStart(rt::Ctx&);
void OnUpdate(rt::Ctx&);
void OnLateUpdate(rt::Ctx&);
void OnFixedUpdate(rt::Ctx&);
void OnQuit(rt::Ctx&);
void OnSceneLoaded(rt::Ctx&);
void BindEvents(rt::Ctx&);
rt::Json CompiledScene();
rt::Json CompiledProgram();
#endif
namespace {
// Own the entire simulation here. The context and resource handles must be
// destroyed before the worker reports completion or accepts another request.
rt::Json run(const std::vector<std::string>& args, bool worker) {
    rt::Ctx ctx;
    try {
        int frames=60; std::string path, output, replay_path, audio_output, ui_replay_path;
        auto project_root=std::filesystem::current_path();
        std::map<unsigned long long,std::vector<rt::InputEvent>> replay;
        std::map<unsigned long long,std::vector<rt::Json>> ui_replay;
        bool private_saves=false;
        bool inspect_layout=false;
        int width=960, height=640;
        for(std::size_t i=0;i<args.size();++i) {
            const auto& a=args[i];
            auto next=[&]() -> std::string { if(++i>=args.size()) throw std::runtime_error("Missing argument for "+a); return args[i]; };
            if(a=="--ir") path=next();
            else if(a=="--frames") frames=std::stoi(next());
            else if(a=="--dt") ctx.dt=std::stod(next());
            else if(a=="--budget") ctx.budget=std::stoi(next());
            else if(a=="--key") ctx.keys.insert(next());
            else if(a=="--input-replay") replay_path=next();
            else if(a=="--ui-replay") ui_replay_path=next();
            else if(a=="--viewport-size") {
                width=std::stoi(next());
                height=std::stoi(next());
                if(width<1 || width>16384 || height<1 || height>16384)
                    throw std::runtime_error("Invalid replay viewport");
                inspect_layout=true;
            }
            else if(a=="--output") output=next();
            else if(a=="--project-root") project_root=std::filesystem::u8path(next());
            else if(a=="--audio-output") audio_output=next();
            else if(a=="--save-root") {
                ctx.saves.base=std::filesystem::u8path(next());
                private_saves=!ctx.saves.base.empty();
            }
            else throw std::runtime_error("Unknown option: "+a);
        }
        if(worker && (output.empty() || !private_saves))
            throw std::runtime_error("Worker requires --output and --save-root");
        if(frames<0 || frames>1000000 || ctx.dt<0 || !std::isfinite(ctx.dt) || ctx.budget<1)
            throw std::runtime_error("Invalid simulation limits");
        const double host_dt=ctx.dt; ctx.unscaled_dt=host_dt;
        if(!replay_path.empty()) {
            if(!ctx.keys.empty()) throw std::runtime_error("Use either --key or --input-replay");
            std::ifstream file(std::filesystem::u8path(replay_path));
            if(!file) throw std::runtime_error("Cannot open input replay");
            rt::Json data; file>>data; replay=rt::LoadInputReplay(data);
        }
        if(!ui_replay_path.empty()) {
            std::ifstream file(std::filesystem::u8path(ui_replay_path));
            if(!file) throw std::runtime_error("Cannot open UI replay");
            rt::Json data; file>>data; ui_replay=rt::LoadUiReplay(data);
        }
#ifdef NODE_ENGINE_COMPILED
        const auto ir=CompiledProgram();
        rt::ConfigureSceneProject(ctx,ir,project_root,false,BindEvents,OnFixedUpdate);
#else
        if(path.empty()) throw std::runtime_error("--ir is required");
        std::ifstream file(std::filesystem::u8path(path));
        if(!file) throw std::runtime_error("Cannot read IR: "+path);
        rt::Json ir; file>>ir;
        if(ir.at("version")!=1) throw std::runtime_error("Unsupported IR version");
        rt::ConfigureSceneProject(ctx,ir,project_root);
#endif
        rt::PrepareAudio(ctx,project_root);
        rt::PrepareAnimations(ctx,project_root);
        rt::PrepareUi(ctx,project_root);
        rt::VerifyGameResources(ctx);
        if(!audio_output.empty()) rt::BeginAudioCapture(ctx,std::filesystem::u8path(audio_output));
        auto loaded=[&]() {
            if(inspect_layout) rt::UpdateUi(ctx,width,height);
            rt::StartEntityLifecycle(ctx); rt::DrainEvents(ctx);
#ifdef NODE_ENGINE_COMPILED
            OnSceneLoaded(ctx);
#else
            const auto& events=rt::CurrentSceneProgram(ctx).at("events");
            if(events.contains("scene_loaded")) rt::Execute(ctx,events.at("scene_loaded"));
#endif
            rt::DrainEvents(ctx);
        };
        auto scene_change=[&]() {
            if(ctx.quit_requested) {rt::CancelSceneChange(ctx); return;}
            if(rt::ProcessSceneChange(ctx)) {loaded(); rt::UpdateUi(ctx,width,height); rt::DrainUiEvents(ctx);}
            rt::DrainEvents(ctx);
        };
        ctx.remaining=ctx.budget;
        loaded();
#ifdef NODE_ENGINE_COMPILED
        OnStart(ctx);
#else
        rt::Execute(ctx,rt::CurrentSceneProgram(ctx).at("events").at("start"));
#endif
        rt::DrainEvents(ctx);
        rt::UpdateUi(ctx,width,height); rt::DrainUiEvents(ctx);
        scene_change();
        if(rt::GameSavePending(ctx)) { rt::ProcessGamePersistence(ctx); rt::DrainEvents(ctx); }
        for(int i=0;i<frames && !ctx.quit_requested;++i) {
            rt::BeginGameFrame(ctx,host_dt);
            auto input=replay.find(ctx.frame);
            rt::AdvanceInput(ctx,input==replay.end() ? std::vector<rt::InputEvent>{} : input->second);
            ctx.remaining=ctx.budget;
            rt::AdvanceContinuations(ctx); rt::DrainEvents(ctx);
            if(auto ui_input=ui_replay.find(ctx.frame); ui_input!=ui_replay.end()) rt::AdvanceUiInput(ctx,ui_input->second);
            rt::DrainUiEvents(ctx);
#ifdef NODE_ENGINE_COMPILED
            OnUpdate(ctx);
#else
            rt::Execute(ctx,rt::CurrentSceneProgram(ctx).at("events").at("update"));
#endif
            rt::DrainEvents(ctx);
            rt::AdvanceTimers(ctx);
            rt::DrainEvents(ctx);
            if(!ctx.time_frozen) rt::AdvancePhysics(ctx);
            rt::AdvanceAudio(ctx,ctx.unscaled_dt);
            rt::AdvanceAnimations(ctx);
            rt::AdvanceSpriteStates(ctx);
            rt::DrainEvents(ctx);
#ifdef NODE_ENGINE_COMPILED
            OnLateUpdate(ctx);
#else
            if(rt::CurrentSceneProgram(ctx).at("events").contains("late_update")) rt::Execute(ctx,rt::CurrentSceneProgram(ctx).at("events").at("late_update"));
#endif
            rt::DrainEvents(ctx);
            rt::EndGameFrame(ctx);
            rt::UpdateUi(ctx,width,height); rt::DrainUiEvents(ctx);
            scene_change();
            if(rt::GameSavePending(ctx)) { rt::ProcessGamePersistence(ctx); rt::DrainEvents(ctx); }
        }
        rt::FinishApplication(ctx,[&]() {
#ifdef NODE_ENGINE_COMPILED
            OnQuit(ctx);
#else
            if(rt::CurrentSceneProgram(ctx).at("events").contains("quit")) rt::Execute(ctx,rt::CurrentSceneProgram(ctx).at("events").at("quit"));
#endif
        },[&]() { rt::UpdateUi(ctx,width,height); },[&]() { rt::ProcessGamePersistence(ctx); rt::DrainEvents(ctx); });
        rt::FinishAudioCapture(ctx);
        auto state=rt::Snapshot(ctx);
        if(inspect_layout && state.contains("ui") && state.at("ui").is_object())
            state["ui"]["widgets"]=rt::InspectUiLayout(ctx);
        auto result=state.dump(worker ? -1 : 2);
        if(output.empty()) std::cout<<result<<"\n";
        else {
            std::ofstream out(std::filesystem::u8path(output));
            if(!out) throw std::runtime_error("Cannot write output: "+output);
            out<<result<<"\n";
            out.close();
            if(!out) throw std::runtime_error("Cannot finish writing output: "+output);
        }
        return nullptr;
    } catch(const std::exception& e) {
        return {{"event","node_error"},{"scene",ctx.scene_name},{"node",ctx.current_node},{"message",e.what()}};
    }
}

#ifndef NODE_ENGINE_COMPILED
int serve() {
    std::cout<<"node-preview/1"<<std::endl;
    std::string line;
    while(std::getline(std::cin,line)) {
        rt::Json error;
        try {
            auto args=rt::Json::parse(line).get<std::vector<std::string>>();
            error=run(args,true);
        } catch(const std::exception& e) {
            error={{"event","request_error"},{"message",e.what()}};
        }
        std::cout<<error.dump(-1,' ',true,rt::Json::error_handler_t::replace)<<std::endl;
        if(!std::cout) return 1;
    }
    return 0;
}
#endif
}

int main(int argc, char** argv) {
#ifdef NODE_ENGINE_NODE_CODE
    RegisterEmbeddedNodeCode();
#endif
#ifndef NODE_ENGINE_COMPILED
    if(argc==2 && std::string_view(argv[1])=="--worker") return serve();
#endif
    const auto error=run({argv+1,argv+argc},false);
    if(!error.is_null()) {
        std::cerr<<error.dump()<<"\n";
        return 1;
    }
    return 0;
}
