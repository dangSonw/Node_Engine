#include "lan_game.hpp"
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <winsock2.h>
#include <ws2tcpip.h>
#else
#include <arpa/inet.h>
#include <fcntl.h>
#include <sys/socket.h>
#include <unistd.h>
#endif
#include <nlohmann/json.hpp>
#include <array>
#include <charconv>
#include <limits>
#include <random>
#include <stdexcept>

namespace rt {
namespace {
using Json = nlohmann::json;
using Values = std::map<std::string,std::string>;
using Tick = std::uint64_t;
constexpr int max_packet=1200;
constexpr int max_peers=4;
constexpr Tick timeout_ms=2000;
constexpr Tick send_interval_ms=50;

struct DatagramSocket {
#ifdef _WIN32
    SOCKET handle=INVALID_SOCKET;
    using Length=int;
    DatagramSocket() {
        WSADATA data{};
        if(WSAStartup(MAKEWORD(2,2),&data)) throw std::runtime_error("Cannot initialize LAN sockets");
    }
    ~DatagramSocket() {
        if(handle!=INVALID_SOCKET) closesocket(handle);
        WSACleanup();
    }
    bool open() {
        handle=socket(AF_INET,SOCK_DGRAM,IPPROTO_UDP);
        u_long nonblocking=1;
        return handle!=INVALID_SOCKET && ioctlsocket(handle,FIONBIO,&nonblocking)==0;
    }
#else
    int handle=-1;
    using Length=socklen_t;
    ~DatagramSocket() { if(handle>=0) close(handle); }
    bool open() {
        handle=socket(AF_INET,SOCK_DGRAM,IPPROTO_UDP);
        return handle>=0 && fcntl(handle,F_SETFL,O_NONBLOCK)==0;
    }
#endif
};

sockaddr_in parse_address(const std::string& endpoint,bool host) {
    sockaddr_in address{};
    address.sin_family=AF_INET;
    const auto colon=endpoint.find(':');
    unsigned port=0;
    if(colon!=std::string::npos) {
        const char* end=endpoint.data()+endpoint.size();
        auto result=std::from_chars(endpoint.data()+colon+1,end,port);
        if(result.ec==std::errc{} && result.ptr==end && port && port<=65535 &&
           inet_pton(AF_INET,endpoint.substr(0,colon).c_str(),&address.sin_addr)==1 &&
           (host || address.sin_addr.s_addr!=INADDR_ANY)) {
            address.sin_port=htons(static_cast<unsigned short>(port));
            return address;
        }
    }
    throw std::runtime_error("Expected LAN IPv4:port with port 1-65535");
}

bool same_endpoint(const sockaddr_in& a,const sockaddr_in& b) {
    return a.sin_port==b.sin_port && a.sin_addr.s_addr==b.sin_addr.s_addr;
}

bool valid_field(const std::string& name,const std::string& value) {
    return !name.empty() && name.size()<=48 && value.size()<=256;
}

// Send complete snapshots only. An over-budget set must never partially replace a good one.
std::string snapshot(const Values& values,const std::string& prefix,Tick id,Tick sequence,int slot) {
    Json fields=Json::object();
    for(auto it=values.lower_bound(prefix);it!=values.end() && it->first.starts_with(prefix);++it) {
        if(fields.size()>=16 || it->first.size()>prefix.size()+48) return {};
        auto name=it->first.substr(prefix.size());
        if(!valid_field(name,it->second)) return {};
        fields[name]=it->second;
    }
    auto text=Json::array({"NE1",id,sequence,slot,std::move(fields)}).dump();
    if(text.size()>max_packet) return {};
    return text;
}

bool valid_packet(const Json& packet) {
    if(!packet.is_array() || packet.size()!=5 || packet[0]!="NE1" ||
       !packet[1].is_number_unsigned() || !packet[2].is_number_unsigned() ||
       !packet[3].is_number_unsigned() || packet[3].get<Tick>()>max_peers ||
       !packet[4].is_object() || packet[4].size()>16) return false;
    for(const auto& [key,value]:packet[4].items())
        if(!value.is_string() || !valid_field(key,value.get_ref<const std::string&>())) return false;
    return true;
}

bool replace_prefix(Values& values,const std::string& prefix,const Values& incoming) {
    bool changed=false;
    auto it=values.lower_bound(prefix);
    while(it!=values.end() && it->first.starts_with(prefix)) {
        if(incoming.contains(it->first)) ++it;
        else { it=values.erase(it); changed=true; }
    }
    for(const auto& [key,value]:incoming) {
        auto [existing,added]=values.try_emplace(key,value);
        if(!added && existing->second==value) continue;
        if(!added) existing->second=value;
        changed=true;
    }
    return changed;
}

std::string peer_prefix(int index) { return "peer/"+std::to_string(index+1)+"/"; }
}

struct LanGame::Session {
    struct Peer {
        sockaddr_in endpoint{};
        Tick id=0,sequence=0,last_seen=0;
    };
    DatagramSocket socket;
    const bool host;
    const sockaddr_in address;
    std::array<Peer,max_peers> peers{};
    Tick id=0,sequence=0,acknowledged=0,next_send=0,last_reply=0;

    Session(bool hosting,const std::string& endpoint):host(hosting),address(parse_address(endpoint,host)) {
        if(!socket.open()) throw std::runtime_error("Cannot open nonblocking LAN socket");
        if(host && bind(socket.handle,reinterpret_cast<const sockaddr*>(&address),sizeof(address))!=0)
            throw std::runtime_error("Cannot bind LAN host at "+endpoint);
        if(!host) id=std::random_device{}();
    }

    void send(const Values& values,const sockaddr_in& to,Tick client,Tick number,int slot) {
        const auto text=snapshot(values,host?"state/":"input/",client,number,slot);
        if(text.empty()) return;
        // No retry queue. A later snapshot supersedes any lost datagram.
        sendto(socket.handle,text.data(),static_cast<int>(text.size()),0,
               reinterpret_cast<const sockaddr*>(&to),sizeof(to));
    }

    bool receive_input(Values& values,Tick now,const sockaddr_in& from,const Json& packet) {
        const auto client=packet[1].get<Tick>(), number=packet[2].get<Tick>();
        int slot=-1;
        for(int i=0;i<max_peers;++i) {
            const auto& peer=peers[i];
            if(!peer.sequence) { if(slot<0) slot=i; continue; }
            if(!same_endpoint(peer.endpoint,from)) continue;
            if(peer.id!=client || number<=peer.sequence) return false;
            slot=i;
            break;
        }
        if(slot<0 || !number) return false;
        peers[slot]={from,client,number,now};
        auto prefix=peer_prefix(slot);
        Values incoming{{prefix+"connected","1"}};
        for(const auto& [name,value]:packet[4].items())
            incoming[prefix+"input/"+name]=value.get<std::string>();
        send(values,from,client,number,slot+1);
        return replace_prefix(values,prefix,incoming);
    }

    bool receive_state(Values& values,Tick now,const Json& packet) {
        const auto number=packet[2].get<Tick>();
        if(packet[1].get<Tick>()!=id || number<=acknowledged || number>sequence) return false;
        acknowledged=number;
        last_reply=now;
        Values incoming;
        for(const auto& [name,value]:packet[4].items())
            incoming["state/"+name]=value.get<std::string>();
        bool changed=replace_prefix(values,"state/",incoming);
        auto slot=std::to_string(packet[3].get<int>());
        if(values["net/slot"]!=slot) { values["net/slot"]=slot; changed=true; }
        return changed;
    }
};

LanGame::LanGame(bool host,const std::string& endpoint):session(std::make_unique<Session>(host,endpoint)) {}
LanGame::~LanGame()=default;

void LanGame::reset(std::string& authority,Values& values) {
    authority=session->host?"server":"owner";
    replace_prefix(values,session->host?"peer/":"state/",{});
    values.erase("net/slot");
    session->acknowledged=session->sequence;
}

void LanGame::update(Tick now,Values& values,std::int64_t& revision) {
    auto& s=*session;
    bool changed=false;
    if(s.host) {
        for(int i=0;i<max_peers;++i) {
            auto& peer=s.peers[i];
            if(peer.sequence && now-peer.last_seen>=timeout_ms) {
                peer={};
                changed|=replace_prefix(values,peer_prefix(i),{});
            }
        }
    } else {
        if(now-s.last_reply>=timeout_ms && values.erase("net/slot")) {
            replace_prefix(values,"state/",{});
            s.acknowledged=s.sequence;
            changed=true;
        }
        if(now>=s.next_send) {
            s.next_send=now+send_interval_ms;
            s.send(values,s.address,s.id,++s.sequence,0);
        }
    }
    // Bound frame work even when the receive queue is constantly readable.
    for(int attempt=0;attempt<16;++attempt) {
        sockaddr_in from{};
        DatagramSocket::Length size=sizeof(from);
        char buffer[max_packet+1];
        auto count=recvfrom(s.socket.handle,buffer,sizeof(buffer),0,reinterpret_cast<sockaddr*>(&from),&size);
        if(count<0) break;
        if(!count || count>max_packet || (!s.host && !same_endpoint(from,s.address))) continue;
        auto packet=Json::parse(buffer,buffer+count,nullptr,false);
        if(!valid_packet(packet) || (packet[3].get<int>()==0)!=s.host) continue;
        changed|=s.host?s.receive_input(values,now,from,packet):s.receive_state(values,now,packet);
    }
    if(changed && revision<std::numeric_limits<std::int64_t>::max()) ++revision;
}
}
