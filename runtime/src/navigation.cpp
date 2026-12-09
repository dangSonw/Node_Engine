#include "runtime.hpp"
#include <DetourCrowd.h>
#include <DetourNavMeshBuilder.h>
#include <glm/gtc/type_ptr.hpp>

namespace rt {
namespace {
void check(bool ok,const char* message) { if(!ok) throw std::runtime_error(message); }
struct Agent { int index; Array<Vec3> patrol; size_t next=0; };
}
struct NavigationCrowd {
    std::unique_ptr<dtNavMesh,decltype(&dtFreeNavMesh)> mesh{dtAllocNavMesh(),dtFreeNavMesh};
    std::unique_ptr<dtCrowd,decltype(&dtFreeCrowd)> crowd{dtAllocCrowd(),dtFreeCrowd};
    std::map<std::string,Agent> agents;
    float radius=0,height=0;
    explicit NavigationCrowd(const Json& data) {
        check(data.at("version")==1,"Unsupported navigation mesh version");
        const auto& raw=data.at("vertices");
        const auto& faces=data.at("polygons");
        check(raw.is_array() && raw.size()>=9 && raw.size()%3==0 && raw.size()/3<65535 &&
              faces.is_array() && !faces.empty() && faces.size()<32768,"Invalid navigation mesh dimensions");
        std::vector<unsigned short> vertices;
        for(const auto& x:raw) {
            check(x.is_number_integer() && x>=0 && x<65535,"Invalid quantized navigation vertex");
            vertices.push_back(x.get<unsigned short>());
        }
        const int nvp=6, count=int(faces.size());
        std::vector<unsigned short> polygons(count*2*nvp,0xffff), flags(count,1);
        std::vector<unsigned char> areas(count,0);
        using Edge=std::pair<int,int>;
        std::map<Edge,std::pair<int,int>> edges;
        for(int p=0;p<count;++p) {
            const auto& face=faces.at(p);
            check(face.is_array() && face.size()>=3 && face.size()<=nvp,"Invalid navigation polygon size");
            std::set<int> unique;
            for(int j=0;j<int(face.size());++j) {
                const auto& v=face.at(j);
                check(v.is_number_integer() && v>=0 && v<vertices.size()/3,"Navigation polygon index out of range");
                int index=v.get<int>(); check(unique.insert(index).second,"Repeated navigation polygon vertex");
                polygons[p*2*nvp+j]=static_cast<unsigned short>(index);
            }
            for(int j=0;j<int(face.size());++j) {
                const int a=polygons[p*2*nvp+j], b=polygons[p*2*nvp+(j+1)%face.size()];
                check(edges.emplace(Edge{a,b},std::pair{p,j}).second,"Nonmanifold navigation polygon edge");
                if(const auto it=edges.find({b,a});it!=edges.end()) {
                    const auto [other,side]=it->second;
                    polygons[other*2*nvp+nvp+side]=static_cast<unsigned short>(p);
                    polygons[p*2*nvp+nvp+j]=static_cast<unsigned short>(other);
                }
            }
        }
        dtNavMeshCreateParams params{};
        params.verts=vertices.data(); params.vertCount=int(vertices.size()/3);
        params.polys=polygons.data(); params.polyCount=count; params.nvp=nvp;
        params.polyAreas=areas.data(); params.polyFlags=flags.data();
        params.walkableRadius=radius=data.at("radius"); params.walkableHeight=height=data.at("height");
        params.cs=data.at("cell"); params.ch=data.at("cell_height"); params.walkableClimb=data.at("climb");
        check(radius>=.025f && radius<=10 && height>0 && height<=20 && params.cs>=.025f && params.cs<=2 &&
              params.ch>0 && params.ch<=2 && params.walkableClimb>=0 && params.walkableClimb<height,
              "Invalid baked navigation clearance");
        for(int i=0;i<3;++i) {
            params.bmin[i]=data.at("min").at(i); params.bmax[i]=data.at("max").at(i);
            check(std::isfinite(params.bmin[i]) && std::isfinite(params.bmax[i]) &&
                  params.bmin[i]<=params.bmax[i],"Invalid navigation bounds");
        }
        params.buildBvTree=true;
        unsigned char* bytes=nullptr;
        int size=0;
        check(mesh && crowd && dtCreateNavMeshData(&params,&bytes,&size),"Detour navigation data creation failed");
        std::unique_ptr<unsigned char,decltype(&dtFree)> guard(bytes,dtFree);
        check(dtStatusSucceed(mesh->init(bytes,size,DT_TILE_FREE_DATA)),"Detour tile creation failed");
        guard.release();
        check(crowd->init(128,radius,mesh.get()),"Detour crowd creation failed");
    }
    bool nearest(Vec3 goal,dtPolyRef& ref,glm::vec3& point) const {
        const glm::vec3 position(finite(goal)), extent(radius*3,height*1.5f,radius*3);
        return dtStatusSucceed(crowd->getNavMeshQuery()->findNearestPoly(glm::value_ptr(position),glm::value_ptr(extent),
               crowd->getFilter(0),&ref,glm::value_ptr(point))) && ref!=0;
    }
    bool target(int index,Vec3 goal) {
        dtPolyRef ref=0;
        glm::vec3 point;
        return nearest(goal,ref,point) && crowd->requestMoveTarget(index,ref,glm::value_ptr(point));
    }
};

bool AddNavAgent(Ctx& c,EntityRef id,double speed,double acceleration) {
    check(finite(speed)>0 && speed<=1000 && finite(acceleration)>0 && acceleration<=10000,"Invalid navigation speed or acceleration");
    if(!IsEntityActive(c,id)) return false;
    if(!c.navigation) {
        const auto features=FeatureMetadata(c);
        if(!features.contains("gameplay") || !features.at("gameplay").contains("navmesh")) return false;
        c.navigation=std::make_shared<NavigationCrowd>(features.at("gameplay").at("navmesh"));
    }
    auto& nav=*c.navigation;
    dtCrowdAgentParams params{};
    params.radius=nav.radius; params.height=nav.height;
    params.maxSpeed=float(speed); params.maxAcceleration=float(acceleration);
    params.collisionQueryRange=nav.radius*12; params.pathOptimizationRange=nav.radius*30;
    params.separationWeight=2.f;
    params.updateFlags=DT_CROWD_ANTICIPATE_TURNS|DT_CROWD_OPTIMIZE_VIS|DT_CROWD_OPTIMIZE_TOPO|
                       DT_CROWD_OBSTACLE_AVOIDANCE|DT_CROWD_SEPARATION;
    if(auto it=nav.agents.find(id.id);it!=nav.agents.end()) {
        nav.crowd->updateAgentParameters(it->second.index,&params); return true;
    }
    dtPolyRef ref=0; glm::vec3 point;
    if(!nav.nearest(GetWorldPosition(c,id),ref,point)) return false;
    int index=nav.crowd->addAgent(glm::value_ptr(point),&params);
    if(index<0) return false;
    nav.agents.emplace(id.id,Agent{index,{},0});
    return true;
}
bool NavMoveTo(Ctx& c,EntityRef id,Vec3 goal) {
    if(!c.navigation || !c.navigation->agents.contains(id.id)) return false;
    auto& agent=c.navigation->agents.at(id.id);
    if(!c.navigation->target(agent.index,goal)) return false;
    agent.patrol.clear(); return true;
}
bool NavPatrol(Ctx& c,EntityRef id,Array<Vec3> points) {
    if(!c.navigation || !c.navigation->agents.contains(id.id) || points.empty() || points.size()>512) return false;
    for(auto& point:points) {
        dtPolyRef ref=0; glm::vec3 projected;
        if(!c.navigation->nearest(point,ref,projected)) return false;
        point=Vec3(projected);
    }
    auto& agent=c.navigation->agents.at(id.id);
    if(!c.navigation->target(agent.index,points.front())) return false;
    agent.patrol=std::move(points); agent.next=0; return true;
}
void RemoveNavAgent(Ctx& c,EntityRef id) {
    if(!c.navigation) return;
    auto& nav=*c.navigation;
    if(auto it=nav.agents.find(id.id);it!=nav.agents.end()) {
        nav.crowd->removeAgent(it->second.index); nav.agents.erase(it);
    }
}
void AdvanceNavCrowd(Ctx& c) {
    if(!c.navigation || c.dt<=0 || c.time_frozen) return;
    auto& nav=*c.navigation;
    for(auto it=nav.agents.begin();it!=nav.agents.end();) {
        if(!EntityExists(c,{it->first}) || !IsEntityActive(c,{it->first})) {
            nav.crowd->removeAgent(it->second.index); it=nav.agents.erase(it);
        } else ++it;
    }
    if(nav.agents.empty()) return;
    const auto steps=std::clamp(int(std::ceil(std::min(c.dt,10.)*30)),1,300);
    for(int step=0;step<steps;++step) nav.crowd->update(float(std::min(c.dt,10.)/steps),nullptr);
    for(auto& [id,agent]:nav.agents) {
        const float* p=nav.crowd->getAgent(agent.index)->npos;
        const Vec3 world(p[0],p[1],p[2]);
        SetPosition(c,{id},WorldToParentPosition(c,{id},world));
        if(!agent.patrol.empty() && glm::distance(world,agent.patrol[agent.next])<std::max(.1f,nav.radius*.8f)) {
            agent.next=(agent.next+1)%agent.patrol.size();
            nav.target(agent.index,agent.patrol[agent.next]);
        }
    }
}
}
