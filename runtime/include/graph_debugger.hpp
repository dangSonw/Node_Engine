#pragma once
#include "graph_trace.hpp"
#include "channel.hpp"
#include <deque>

namespace rt {
struct DebugInterrupt { Json command; };

class GraphDebugger {
    std::set<std::pair<std::string,std::string>> breaks;
    std::vector<std::string> watches;
    std::deque<Json> history;
    bool step_next=false, recording=false;
public:
    std::deque<Json> commands;
    ~GraphDebugger() { graph_trace={}; }
    void configure(const Json& options) {
        std::set<std::pair<std::string,std::string>> updated;
        for(const auto& pair:options.at("breakpoints"))
            updated.emplace(pair.at(0).get<std::string>(),pair.at(1).get<std::string>());
        auto names=options.at("watches").get<std::vector<std::string>>();
        if(names.size()>32 || updated.size()>2048) throw std::runtime_error("Too many graph debugger entries");
        breaks=std::move(updated);
        watches=std::move(names);
        recording=options.value("record",false);
    }
    bool enabled() const { return recording || !breaks.empty() || step_next; }
    void receive(Channel& channel) {
        for(auto& m:channel.receive()) commands.push_back(std::move(m));
    }
    Json pop() {
        auto m=std::move(commands.front()); commands.pop_front(); return m;
    }
    void clear() { step_next=false; history.clear(); }
    Json snapshot(const Ctx& ctx) const {
        Json result=Json::object();
        for(const auto& name:watches) {
            try {
                auto value=VariableJson(GetVariableValue(ctx,name));
                result[name]=value.dump().size()>8192?Json("(value exceeds 8 KiB)"):std::move(value);
            } catch(const std::exception&) { result[name]=nullptr; }
        }
        return {{"node",ctx.current_node},{"scene",ctx.scene_name},{"frame",ctx.frame},
                {"history",history},{"watches",std::move(result)}};
    }
    bool visit(const Ctx& ctx,const char* kind) {
        history.push_back({{"node",ctx.current_node},{"kind",kind},{"scene",ctx.scene_name},{"frame",ctx.frame}});
        if(history.size()>128) history.pop_front();
        return step_next || breaks.contains({ctx.scene_name,ctx.current_node});
    }
    void resume(bool step) { step_next=step; }
};
}
