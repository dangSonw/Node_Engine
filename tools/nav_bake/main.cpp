// Rasterize authored world-space triangles in the editor. Store quantized
// polygon coordinates, independent of the Detour version and host endianness.
#include <Recast.h>
#include <nlohmann/json.hpp>
#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <iostream>
#include <memory>
#include <vector>

using Json=nlohmann::json;
static void check(bool ok,const char* message) { if(!ok) throw std::runtime_error(message); }

int main(int argc,char** argv) {
    try {
        check(argc==3,"Usage: node_nav_bake input.json output.json");
        std::ifstream input(argv[1]); Json data=Json::parse(input);
        const auto vertices=data.at("vertices").get<std::vector<float>>();
        const auto indices=data.at("indices").get<std::vector<int>>();
        check(vertices.size()>=9 && vertices.size()%3==0 && vertices.size()<=3000000,"Invalid vertex count");
        check(indices.size()>=3 && indices.size()%3==0 && indices.size()<=3000000,"Invalid index count");
        for(float v:vertices) check(std::isfinite(v) && std::abs(v)<=1e6,"Geometry outside supported coordinates");
        for(int i:indices) check(i>=0 && size_t(i)<vertices.size()/3,"Invalid mesh index");
        const float radius=data.at("radius"), height=data.at("height"), climb=data.at("climb");
        const float cs=data.at("cell"), ch=cs*.5f, slope=data.at("slope");
        check(cs>=.025f && cs<=2 && radius>=.025f && radius<=10 && height>=2*ch && height<=20 &&
              climb>=0 && climb<height && slope>=0 && slope<89,"Invalid navmesh bake settings");
        rcContext context;
        const int nv=int(vertices.size()/3), nt=int(indices.size()/3);
        float lo[3],hi[3]; rcCalcBounds(vertices.data(),nv,lo,hi);
        lo[1]-=ch; hi[1]+=height;
        int width=0,depth=0; rcCalcGridSize(lo,hi,cs,&width,&depth);
        check(width>0 && depth>0 && int64_t(width)*depth<=4000000 && (hi[1]-lo[1])/ch<RC_SPAN_MAX_HEIGHT,
              "Navmesh voxel budget exceeded; increase cell size or reduce the selection");
        const int walk_height=std::max(3,int(std::ceil(height/ch)));
        const int walk_climb=int(std::floor(climb/ch));
        std::unique_ptr<rcHeightfield,decltype(&rcFreeHeightField)> solid(rcAllocHeightfield(),rcFreeHeightField);
        check(solid && rcCreateHeightfield(&context,*solid,width,depth,lo,hi,cs,ch),"Heightfield creation failed");
        std::vector<unsigned char> areas(nt,RC_NULL_AREA);
        rcMarkWalkableTriangles(&context,slope,vertices.data(),nv,indices.data(),nt,areas.data());
        check(rcRasterizeTriangles(&context,vertices.data(),nv,indices.data(),areas.data(),nt,*solid,walk_climb),
              "Triangle rasterization failed");
        rcFilterLowHangingWalkableObstacles(&context,walk_climb,*solid);
        rcFilterLedgeSpans(&context,walk_height,walk_climb,*solid);
        rcFilterWalkableLowHeightSpans(&context,walk_height,*solid);
        std::unique_ptr<rcCompactHeightfield,decltype(&rcFreeCompactHeightfield)> compact(rcAllocCompactHeightfield(),rcFreeCompactHeightfield);
        check(compact && rcBuildCompactHeightfield(&context,walk_height,walk_climb,*solid,*compact),"Compact heightfield failed");
        solid.reset();
        check(rcErodeWalkableArea(&context,int(std::ceil(radius/cs)),*compact),"Walkable erosion failed");
        check(rcBuildRegionsMonotone(&context,*compact,0,4,16),"Region build failed");
        std::unique_ptr<rcContourSet,decltype(&rcFreeContourSet)> contours(rcAllocContourSet(),rcFreeContourSet);
        check(contours && rcBuildContours(&context,*compact,1.1f,16,*contours),"Contour build failed");
        std::unique_ptr<rcPolyMesh,decltype(&rcFreePolyMesh)> mesh(rcAllocPolyMesh(),rcFreePolyMesh);
        check(mesh && rcBuildPolyMesh(&context,*contours,6,*mesh) && mesh->npolys>0,"No walkable polygon; check mesh winding, cell size and agent clearance");
        check(mesh->npolys<32768 && mesh->nverts<65535,"Navmesh exceeds single tile limits");
        Json polygons=Json::array();
        for(int p=0;p<mesh->npolys;++p) {
            Json polygon=Json::array();
            for(int j=0;j<mesh->nvp;++j) {
                auto index=mesh->polys[p*2*mesh->nvp+j];
                if(index==RC_MESH_NULL_IDX) break;
                polygon.push_back(index);
            }
            polygons.push_back(std::move(polygon));
        }
        Json result={{"version",1},{"cell",cs},{"cell_height",ch},{"radius",radius},{"height",height},{"climb",climb},
            {"min",mesh->bmin},{"max",mesh->bmax},{"vertices",std::vector<unsigned short>(mesh->verts,mesh->verts+mesh->nverts*3)},
            {"polygons",std::move(polygons)}};
        std::ofstream out(argv[2]); out<<result.dump(); check(out.good(),"Cannot write navmesh");
        return 0;
    } catch(const std::exception& error) { std::cerr<<error.what()<<"\n"; return 1; }
}
