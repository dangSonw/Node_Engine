#pragma once
#include <cstdint>
#include <map>
#include <memory>
#include <string>

namespace rt {
class LanGame {
    struct Session;
    std::unique_ptr<Session> session;
public:
    LanGame(bool host, const std::string& endpoint);
    ~LanGame();
    void reset(std::string& authority, std::map<std::string,std::string>& values);
    void update(std::uint64_t now, std::map<std::string,std::string>& values, std::int64_t& revision);
};
}
