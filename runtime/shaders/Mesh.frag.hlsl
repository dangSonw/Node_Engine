#include "Ripples.hlsli"
#include "Atmosphere.hlsli"
// SDL's SPIR-V backend requires a combined sampler in set 2, binding 0.
#include "Environment.hlsli"
#include "SurfaceGraph.hlsli"
#include "Shadows.hlsli"
[[vk::combinedImageSampler]] Texture2D<float4> BaseColor : register(t0, space2);
[[vk::combinedImageSampler]] SamplerState TextureSampler : register(s0, space2);
[[vk::combinedImageSampler]] Texture2D<float4> NormalMap : register(t1, space2);
[[vk::combinedImageSampler]] SamplerState NormalSampler : register(s1, space2);
[[vk::combinedImageSampler]] Texture2D<float4> EnvironmentAtlas : register(t2, space2);
[[vk::combinedImageSampler]] SamplerState EnvironmentSampler : register(s2, space2);
cbuffer Material : register(b0, space3) {
    float4 parameters;
    float4 baseColor;
    float4 uvBounds;
    float4 pbr;
    float4 emission;
    float4 lightDirectionIntensity[4];
    float4 lightColorKind[4];
    float4 cameraPosition;
    float4 environmentSettings;
    float4 waterSettings;
    float4 airHorizon,airZenith,airSun;
};
struct Input {
    float4 Color : TEXCOORD0;
    float2 UV : TEXCOORD1;
    float Shade : TEXCOORD2;
    float3 WorldPosition : TEXCOORD3;
    float3 WorldNormal : TEXCOORD4;
};
float4 main(Input input) : SV_Target0 {
    float2 uv = parameters.w != 0 ? clamp(input.UV, uvBounds.xy, uvBounds.zw) : input.UV;
    float4 color = input.Color * baseColor * BaseColor.Sample(TextureSampler, uv);
    color.rgb=surfaceColor(color.rgb,uv,input.WorldNormal);
    if (waterSettings.x==0 && pbr.z != 0 && parameters.z == 0) {
        float3 N = normalize(input.WorldNormal);
        if (pbr.w != 0) {
            float3 encoded = NormalMap.Sample(NormalSampler, uv).xyz * 2.0 - 1.0;
            encoded.xy *= pbr.w;
            float3 up = abs(N.y) < .99 ? float3(0,1,0) : float3(1,0,0);
            float3 T = normalize(cross(up, N));
            float3 B = normalize(cross(N, T));
            float3 dx=ddx(input.WorldPosition),dy=ddy(input.WorldPosition);
            float2 ux=ddx(uv),uy=ddy(uv);
            float det=ux.x*uy.y-ux.y*uy.x;
            if(abs(det)>1e-9) {
                float3 u=(dx*uy.y-dy*ux.y)*sign(det);
                u-=N*dot(N,u);
                if(dot(u,u)>1e-15) {
                    T=normalize(u);
                    B=cross(N,T)*sign(dot(cross(N,T),(dy*ux.x-dx*uy.x)*sign(det)));
                }
            }
            N = normalize(T * encoded.x + B * encoded.y + N * max(encoded.z, .05));
        }
        float3 V = normalize(cameraPosition.xyz - input.WorldPosition);
        float NdotV = max(saturate(dot(N, V)), .001);
        float roughness = clamp(pbr.y, .045, 1.0);
        float alpha = roughness * roughness;
        float alpha2 = alpha * alpha;
        float k = (roughness + 1.0) * (roughness + 1.0) / 8.0;
        float Gv = NdotV / (NdotV * (1.0 - k) + k);
        float3 F0 = lerp(float3(.04,.04,.04), color.rgb, pbr.x);
        float3 lighting = 0;
        for (int light = 0; light < 4; ++light) {
            if (lightDirectionIntensity[light].w <= 0) continue;
            float3 toLight = lightDirectionIntensity[light].xyz - input.WorldPosition * lightColorKind[light].w;
            float distanceToLight = length(toLight);
            float3 L = normalize(toLight);
            float3 H = normalize(L + V);
            float NdotL = saturate(dot(N, L));
            float NdotH = max(saturate(dot(N, H)), .001);
            float VdotH = max(saturate(dot(V, H)), .001);
            float denom = NdotH * NdotH * (alpha2 - 1.0) + 1.0;
            float D = alpha2 / max(3.14159265 * denom * denom, .0001);
            float Gl = NdotL / (NdotL * (1.0 - k) + k);
            float3 F = F0 + (1.0 - F0) * pow(1.0 - VdotH, 5.0);
            float3 specular = (D * Gv * Gl * F) / max(4.0 * NdotV * NdotL, .001);
            float3 diffuse = (1.0 - F) * (1.0 - pbr.x) * color.rgb / 3.14159265;
            float attenuation = lightColorKind[light].w == 0 ? 1.0 : 1.0 / max(1.0 + distanceToLight * distanceToLight, 1.0);
            if(dot(lightCone[light].xyz,lightCone[light].xyz)>.5) {
                float outer=lightCone[light].w;
                attenuation*=smoothstep(outer,lerp(outer,1,.3),dot(-L,lightCone[light].xyz));
            }
            if((int)shadowSettings.x==light) attenuation*=visibility(input.WorldPosition,NdotL,cascadeIndex(input.WorldPosition));
            lighting += (diffuse + specular) * lightColorKind[light].rgb * lightDirectionIntensity[light].w * attenuation * NdotL;
        }
        if(airSun.w>0) {
            float3 refl=airGradient(reflect(-V,N),airHorizon.rgb,airZenith.rgb);
            lighting+=airZenith.w*(lerp(airHorizon.rgb,airZenith.rgb,saturate(N.y))*.65*color.rgb + refl*F0);
        } else if (environmentSettings.x > 0) {
            float3 R = reflect(-V, N);
            float level = roughness * 4;
            float2 uv0 = EnvironmentUV(R, 1+floor(level), environmentSettings.y);
            float2 uv1 = EnvironmentUV(R, min(5,2+floor(level)), environmentSettings.y);
            float3 specular = lerp(EnvironmentAtlas.SampleLevel(EnvironmentSampler,uv0,0).rgb,
                                   EnvironmentAtlas.SampleLevel(EnvironmentSampler,uv1,0).rgb, frac(level));
            float3 irradiance = EnvironmentAtlas.SampleLevel(EnvironmentSampler,
                                EnvironmentUV(N,6,environmentSettings.y),0).rgb;
            float3 F = F0 + (max(1-roughness,F0) - F0)*pow(1-NdotV,5);
            lighting += environmentSettings.x * (specular * F + irradiance * color.rgb * (1-F) * (1-pbr.x));
        }
        color.rgb = lighting + emission.rgb;
    } else {
        color.rgb *= parameters.z != 0 ? 1 : input.Shade;
    }
    if(waterSettings.x>0) {
        float3 N=normalize(input.WorldNormal),V=normalize(cameraPosition.xyz-input.WorldPosition);
        if(waterSettings.z>0) N=rippleNormal(N,input.WorldPosition.xz,waterSettings.w,waterSettings.z);
        float f=.02+.98*pow(1-saturate(dot(N,V)),5);
        float3 R=reflect(-V,N);
        float3 sky=environmentSettings.x>0?EnvironmentAtlas.SampleLevel(EnvironmentSampler,EnvironmentUV(R,1,environmentSettings.y),0).rgb*environmentSettings.x:
            lerp(float3(.14,.3,.42),float3(.55,.74,.92),saturate(R.y));
        if(airSun.w>0) sky=airGradient(R,airHorizon.rgb,airZenith.rgb);
        float3 L=N, sunlight=0;
        [unroll] for(int i=0;i<4;++i) {
            if(lightColorKind[i].w==0 && lightDirectionIntensity[i].w>0 && dot(lightDirectionIntensity[i].xyz,lightDirectionIntensity[i].xyz)>0) {
                L=normalize(lightDirectionIntensity[i].xyz);
                sunlight=lightDirectionIntensity[i].w*lightColorKind[i].rgb;
                break;
            }
        }
        float gloss=pow(saturate(dot(reflect(-L,N),V)),waterSettings.z>0?210:80);
        color.rgb=lerp((airSun.w>0?airZenith.w:1)*float3(.012,.12,.15)*(.45+.55*saturate(dot(N,L))),sky,f)+gloss*sunlight*.35;
        if(waterSettings.x>1) {
            // Vertex alpha holds normalized bathymetry. Refraction limits the
            // underwater path angle even when the camera looks along the surface.
            float depth=(waterSettings.x-1)*input.Color.a;
            float path=depth*rsqrt(max(.44,1-(1-pow(saturate(dot(N,V)),2))*.56));
            float3 transmission=exp(-path*float3(1.48,.72,.43));
            float shade=visibility(input.WorldPosition,saturate(dot(N,L)),shadowSettings.x>=0?cascadeIndex(input.WorldPosition):-1);
            float3 bed=float3(.20,.154,.086);
            float3 diffuse=lerp(float3(.009,.059,.057),bed,transmission);
            float3 light=airSun.w>0 ? .22*airZenith.w+sunlight*(shade*saturate(L.y)*.50) : 1;
            color.rgb=lerp(diffuse*light,sky,f)+gloss*sunlight*shade*.35;
        }
        color.rgb=lerp(color.rgb,float3(.8,.92,.95),saturate(input.Shade*waterSettings.y));
    }
    if(shadowSettings.x>=0 && shadowSettings.w>0) {
        int c=cascadeIndex(input.WorldPosition);
        if(shadowSettings.w<1.5) color.rgb*= c==0?float3(1,.35,.35):(c==1?float3(.35,1,.35):float3(.35,.35,1));
        else color.rgb=visibility(input.WorldPosition,1,c);
    }
    if (parameters.x == 1 && color.a < parameters.y) discard;
    if (parameters.x != 2) color.a = 1;
    if(airSun.w>0) color.rgb=airFog(color.rgb,input.WorldPosition,cameraPosition.xyz,airHorizon);
    if(environmentSettings.w>0 && parameters.x!=2) color.a=0; // Tag visible water in the intermediate scene target.
    return color;
}
