#include "runtime.hpp"
#include "water.hpp"
#include <complex>
#include <numbers>
#include <random>

namespace rt {
namespace {
constexpr int N=WaterField::size;
constexpr float tau=2*std::numbers::pi_v<float>;
using Complex=std::complex<float>;
using Grid=std::array<Complex,N*N>;

void inverse_fft(Complex* row,int stride) {
    for(int i=1,j=0;i<N;++i) {
        int bit=N/2;
        while(j&bit) { j^=bit; bit/=2; }
        j^=bit;
        if(i<j) std::swap(row[i*stride],row[j*stride]);
    }
    for(int width=2;width<=N;width*=2) {
        auto step=std::polar(1.f,tau/width);
        for(int x=0;x<N;x+=width) {
            Complex w(1);
            for(int k=0;k<width/2;++k) {
                auto a=row[(x+k)*stride], b=w*row[(x+k+width/2)*stride];
                row[(x+k)*stride]=a+b; row[(x+k+width/2)*stride]=a-b; w*=step;
            }
        }
    }
    for(int x=0;x<N;++x) row[x*stride]/=float(N);
}
}
WaterField::WaterField(const Json& settings,double time) {
    period=std::max(.1f,settings.value("period",8.f));
    const float amp=settings.value("amplitude",.3f);
    const float t=float(time)*settings.value("speed",1.f);
    if(settings.value("mode",std::string("Gerstner"))=="FFT") {
        Grid h0{},spectrum{};
        std::mt19937 rng(settings.value("seed",42));
        std::normal_distribution<float> noise(0,1);
        const float wind=period*.45f;
        for(int z=0;z<N;++z) for(int x=0;x<N;++x) {
            glm::vec2 k{(x<N/2?x:x-N)*tau/period,(z<N/2?z:z-N)*tau/period};
            float k2=glm::dot(k,k);
            if(k2==0) continue;
            float kw=glm::dot(glm::normalize(k),glm::normalize(glm::vec2(1,.45)));
            float phillips=std::exp(-1/(k2*wind*wind))*kw*kw*std::exp(-k2*.02f)/(k2*k2);
            h0[z*N+x]=Complex(noise(rng),noise(rng))*std::sqrt(phillips*.5f);
        }
        float power=0;
        for(auto s:h0) power+=std::norm(s);
        float normalize=amp*N*N/std::sqrt(std::max(.001f,2*power));
        for(int z=0;z<N;++z) for(int x=0;x<N;++x) {
            int ix=x<N/2?x:x-N, iz=z<N/2?z:z-N;
            float omega=std::sqrt(9.81f*tau/period*std::hypot(float(ix),float(iz)));
            auto phase=std::polar(1.f,omega*t);
            spectrum[z*N+x]=normalize*(h0[z*N+x]*phase+std::conj(h0[((N-z)%N)*N+(N-x)%N]*phase));
        }
        for(int i=0;i<N;++i) inverse_fft(spectrum.data()+i*N,1);
        for(int i=0;i<N;++i) inverse_fft(spectrum.data()+i,N);
        for(int i=0;i<N*N;++i) displacement[i]={0,spectrum[i].real(),0,0};
    } else {
        constexpr int waves[3][2]={{1,0},{1,2},{-2,1}};
        for(int z=0;z<N;++z) for(int x=0;x<N;++x) {
            glm::vec3 offset(0);
            for(int j=0;j<3;++j) {
                glm::vec2 k{waves[j][0],waves[j][1]};
                float length=glm::length(k), a=amp/(1<<j);
                float phase=tau*(k.x*x+k.y*z)/N-std::sqrt(9.81f*tau*length/period)*t+j;
                auto lateral=.45f*a*std::cos(phase)*k/length;
                offset+=glm::vec3(lateral.x,a*std::sin(phase),lateral.y);
            }
            displacement[z*N+x]=glm::vec4(offset,0);
        }
    }
    for(int z=0;z<N;++z) for(int x=0;x<N;++x) {
        auto height=[&](int i,int j){ return displacement[((j+N)%N)*N+((i+N)%N)].y; };
        float curvature=4*height(x,z)-height(x+1,z)-height(x-1,z)-height(x,z+1)-height(x,z-1);
        displacement[z*N+x].w=glm::smoothstep(.08f,.45f,curvature/std::max(.001f,amp));
    }
}
glm::vec4 WaterField::sample(float x,float z) const {
    float u=(x/period-std::floor(x/period))*N,v=(z/period-std::floor(z/period))*N;
    int i=int(u)%N,j=int(v)%N;
    auto at=[&](int dx,int dz){return displacement[((j+dz)%N)*N+(i+dx)%N];};
    return glm::mix(glm::mix(at(0,0),at(1,0),u-std::floor(u)),glm::mix(at(0,1),at(1,1),u-std::floor(u)),v-std::floor(v));
}
void ApplyWaterBuoyancy(Ctx& c,double time) {
    const auto& features=FeatureMetadata(c);
    auto three=features.find("3d");
    if(three==features.end() || !three->contains("water")) return;
    const auto& w=three->at("water");
    const auto bodies=w.find("bodies");
    EntityRef surface{w.value("entity",std::string{})};
    if(bodies==w.end() || bodies->empty() || !EntityExists(c,surface) || !IsEntityActive(c,surface)) return;
    auto transform=GetWorldMatrix(c,surface);
    if(std::abs(glm::determinant(transform))<1e-9) return;
    auto inverse=glm::inverse(transform);
    WaterField field(w,time);
    for(const auto& name:*bodies) {
        EntityRef body{name.get<std::string>()};
        if(!HasBody(c,body) || !IsEntityActive(c,body) || c.physics->settings(body.id).motion!="dynamic") continue;
        auto pos=GetWorldPosition(c,body);
        auto local=glm::dvec3(inverse*glm::dvec4(pos,1));
        if(std::max(std::abs(local.x),std::abs(local.z))>w.value("extent",20.)*.5) continue;
        auto uv=glm::vec2(local.x,local.z);
        for(int i=0;i<3;++i) {
            auto d=field.sample(uv.x,uv.y);
            uv={float(local.x)-d.x,float(local.z)-d.z};
        }
        auto d=field.sample(uv.x,uv.y);
        auto top=transform*glm::dvec4(local.x,d.y,local.z,1);
        double immersed=top.y-pos.y+w.value("draft",.35);
        if(immersed>0) {
            auto velocity=GetBodyVelocity(c,body);
            double lift=std::clamp(28*immersed-5*velocity.y,0.,80.);
            ApplyForce(c,body,GetBodyMass(c,body)*Vec3(-1.8*velocity.x,lift,-1.8*velocity.z));
        }
    }
}
}
