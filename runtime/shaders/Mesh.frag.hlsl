#include "Ripples.hlsli"
#include "WeatherSurface.hlsli"
#include "Atmosphere.hlsli"
// SDL's SPIR-V backend requires a combined sampler in set 2, binding 0.
#include "Environment.hlsli"
#include "Shadows.hlsli"
[[vk::combinedImageSampler]] Texture2D<float> shelterDepth : register(t4,space2);
[[vk::combinedImageSampler]] SamplerState shelterSampler : register(s4,space2);
#include "Shelter.hlsli"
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
#ifndef BASIC_MATERIAL
    float4 pbr;
    float4 emission;
    float4 cameraPosition;
    float4 environmentSettings;
    float4 waterSettings;
    float4 airHorizon,airZenith,airSun;
    float4 weatherSurface; // Wetness, snow, elapsed seconds, seed.
#endif
    float4 spriteLighting; // Cool mix, warm emission, point light gain, ink response.
    float4 spriteWave; // UV displacement and spatial frequencies in radians.
    float4 spritePhase; // Phase, signed edge, seconds, opacity register + 1 (-1 disables graph).
};
#ifndef BASIC_MATERIAL
#include "SurfaceGraph.hlsli"
#endif
struct Input {
    float4 Color : TEXCOORD0;
    float2 UV : TEXCOORD1;
    float Shade : TEXCOORD2;
    float3 WorldPosition : TEXCOORD3;
    float3 WorldNormal : TEXCOORD4;
#ifdef TEMPORAL
    float4 PreviousClip : TEXCOORD5;
    float4 CurrentClip : TEXCOORD6;
#endif
};
#ifdef TEMPORAL
float4 main(Input input, out float4 motion : SV_Target1) : SV_Target0 {
    float4 old=input.PreviousClip, now=input.CurrentClip;
    float2 delta=(old.xy/max(old.w,1e-5)-now.xy/now.w)*float2(.5,-.5);
    // Clip W is linear eye depth for perspective cameras. Orthographic W is constant.
    float2 depths=float2(old.w,now.w);
    if(all(depths==1)) depths=float2(old.z,now.z)+1;
    motion=float4(clamp(delta,-2,2),clamp(depths,0,65504));
#else
float4 main(Input input) : SV_Target0 {
#endif
    float2 uv=input.UV;
    if(parameters.w!=0) {
        if(any(spriteWave.xy!=0)) {
            // Compute a local wave in one atlas cell, then clamp the sample to that cell.
            float2 span=max(uvBounds.zw-uvBounds.xy,1e-6);
            float2 local=saturate((uv-uvBounds.xy)/span);
            float edge=spritePhase.y<0 ? 1-local.x : local.x;
            float weight=lerp(1,smoothstep(.47,.97,edge),abs(spritePhase.y));
            float angle=dot(local,spriteWave.zw)+spritePhase.x;
            float wave=sin(angle)+.4*sin(1.47*spritePhase.x+7*local.y);
            uv+=span*spriteWave.xy*weight*wave;
        }
        uv=clamp(uv,uvBounds.xy,uvBounds.zw);
    }
    float4 texel=BaseColor.Sample(TextureSampler,uv);
    if(spriteLighting.w>0) texel.a=smoothstep(.12,.92,texel.a);
    float4 color=input.Color*baseColor*texel;
#ifdef BASIC_MATERIAL
    color.rgb *= parameters.z != 0 ? 1 : input.Shade;
#else
    // Evaluate derivatives before the per-pixel branches and cascade selection.
    float3 receiverDx=ddx(input.WorldPosition),receiverDy=ddy(input.WorldPosition);
    if(spritePhase.w>=0)
        color=surfaceColor(color,uv,input.WorldNormal,input.WorldPosition);
    bool weatherEnabled = parameters.z == 0 && parameters.w == 0 && any(weatherSurface.xy > 0);
    float4 localWeather = weatherSurface;
    if (weatherEnabled && programHeader.z > 0) {
        float amount = surfaceLevelAt(input.WorldPosition.xz);
        localWeather.xy = weatherSurface.x > 0 ? float2(amount, 0) : float2(0, amount);
    }
    float exposure = 1;
    if (weatherEnabled && sheltered(input.WorldPosition, shelterMatrix, .001)) exposure = 0;
    float2 coverage = 0;
    if (weatherEnabled && exposure > 0 && waterSettings.x == 0 && any(localWeather.xy > 0))
        coverage = surfaceCoverage(input.WorldPosition.xz, input.WorldNormal, localWeather, color.rgb);
    if(spriteLighting.w>0 && parameters.z==0 && pbr.z!=0) {
        // Flat painted surfaces receive fill light and a soft local pool, without specular glare.
        float3 pigment=sqrt(max(color.rgb,0));
        float3 lit=0;
        for(int i=0;i<lightCount.x;++i) {
            float3 light=lights[i].colorKind.rgb*lights[i].directionIntensity.w;
            if(lights[i].colorKind.w==0) {
                lit+=pigment*light*.83;
            } else {
                float3 delta=lights[i].directionIntensity.xyz-input.WorldPosition;
                float d2=max(dot(delta,delta),.0001);
                float3 direction=delta*rsqrt(d2);
                float response=saturate(dot(normalize(input.WorldNormal),direction)+.12);
                if(dot(lights[i].cone.xyz,lights[i].cone.xyz)>.5) {
                    float outer=lights[i].cone.w;
                    response*=smoothstep(outer,lerp(outer,1,.3),dot(-direction,lights[i].cone.xyz));
                }
                lit+=light*spriteLighting.z*response*(.16+.96*pigment)/(.08+3*d2);
            }
        }
        color.rgb=lit*lit;
    } else if (waterSettings.x==0 && pbr.z != 0 && parameters.z == 0) {
        float3 N = normalize(input.WorldNormal);
        if (pbr.w != 0) {
            float3 encoded = NormalMap.Sample(NormalSampler, uv).xyz * 2.0 - 1.0;
            encoded.xy *= pbr.w;
            float3 up = abs(N.y) < .99 ? float3(0,1,0) : float3(1,0,0);
            float3 T = normalize(cross(up, N));
            float3 B = normalize(cross(N, T));
            float3 dx=receiverDx,dy=receiverDy;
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
        float roughness = clamp(pbr.y, .045, 1.0);
        float metallic = pbr.x;
        if (weatherEnabled) {
            roughness = lerp(roughness, min(roughness, .16), coverage.x);
            roughness = lerp(roughness, .88, coverage.y);
            metallic *= 1 - coverage.y;
            if (weatherSurface.x > 0)
                N = rainNormal(N, input.WorldPosition.xz, weatherSurface.z, weatherSurface.w, .055 * coverage.x * coverage.x);
        }
        float3 V = normalize(cameraPosition.xyz - input.WorldPosition);
        float NdotV = max(saturate(dot(N, V)), .001);
        float alpha = roughness * roughness;
        float alpha2 = alpha * alpha;
        float k = (roughness + 1.0) * (roughness + 1.0) / 8.0;
        float Gv = NdotV / (NdotV * (1.0 - k) + k);
        float3 F0 = lerp(float3(.04,.04,.04), color.rgb, metallic);
        float3 lighting = 0;
        for (int light = 0; light < lightCount.x; ++light) {
            if (lights[light].directionIntensity.w <= 0) continue;
            float3 toLight = lights[light].directionIntensity.xyz - input.WorldPosition * lights[light].colorKind.w;
            float distanceToLight = length(toLight);
            if (distanceToLight < 1e-6) continue;
            float3 L = toLight / distanceToLight;
            float3 H = normalize(L + V);
            float NdotL = saturate(dot(N, L));
            float NdotH = max(saturate(dot(N, H)), .001);
            float VdotH = max(saturate(dot(V, H)), .001);
            float denom = NdotH * NdotH * (alpha2 - 1.0) + 1.0;
            float D = alpha2 / max(3.14159265 * denom * denom, .0001);
            float Gl = NdotL / (NdotL * (1.0 - k) + k);
            float3 F = F0 + (1.0 - F0) * pow(1.0 - VdotH, 5.0);
            float3 specular = (D * Gv * Gl * F) / max(4.0 * NdotV * NdotL, .001);
            float3 diffuse = (1.0 - F) * (1.0 - metallic) * color.rgb / 3.14159265;
            float attenuation = lights[light].colorKind.w == 0 ? 1.0 : 1.0 / max(1.0 + distanceToLight * distanceToLight, 1.0);
            if (lights[light].colorKind.w != 0) attenuation*=spriteLighting.z;
            if(dot(lights[light].cone.xyz,lights[light].cone.xyz)>.5) {
                float outer=lights[light].cone.w;
                attenuation*=smoothstep(outer,lerp(outer,1,.3),dot(-L,lights[light].cone.xyz));
            }
            if((int)shadowSettings.x==light) attenuation*=visibility(input.WorldPosition,NdotL,cascadeIndex(input.WorldPosition),receiverDx,receiverDy);
            lighting += (diffuse + specular) * lights[light].colorKind.rgb * lights[light].directionIntensity.w * attenuation * NdotL;
        }
        if(airSun.w>0) {
            float3 refl=airGradient(reflect(-V,N),airHorizon.rgb,airZenith.rgb);
            float3 reflectance = F0;
            if (coverage.x > 0)
                reflectance += (1 - F0) * coverage.x * pow(1 - NdotV, 5);
            lighting+=environmentSettings.z*airZenith.w*(lerp(airHorizon.rgb,airZenith.rgb,saturate(N.y))*.65*color.rgb + refl*reflectance);
        }
        if (environmentSettings.x > 0 && environmentSettings.z < 1) {
            float3 R = reflect(-V, N);
            float level = roughness * 4;
            float2 uv0 = EnvironmentUV(R, 1+floor(level), environmentSettings.y);
            float2 uv1 = EnvironmentUV(R, min(5,2+floor(level)), environmentSettings.y);
            float3 specular = lerp(EnvironmentAtlas.SampleLevel(EnvironmentSampler,uv0,0).rgb,
                                   EnvironmentAtlas.SampleLevel(EnvironmentSampler,uv1,0).rgb, frac(level));
            float3 irradiance = EnvironmentAtlas.SampleLevel(EnvironmentSampler,
                                EnvironmentUV(N,6,environmentSettings.y),0).rgb;
            float3 F = F0 + (max(1-roughness,F0) - F0)*pow(1-NdotV,5);
            lighting += (1-environmentSettings.z)*environmentSettings.x * (specular * F + irradiance * color.rgb * (1-F) * (1-metallic));
        }
        color.rgb = lighting + emission.rgb;
    } else if(waterSettings.x==0) {
        color.rgb *= parameters.z != 0 ? 1 : input.Shade;
    }
    if(waterSettings.x>0) {
        float3 N=normalize(input.WorldNormal),V=normalize(cameraPosition.xyz-input.WorldPosition);
        if(waterSettings.z>0) N=rippleNormal(N,input.WorldPosition.xz,waterSettings.w,waterSettings.z);
        if (weatherEnabled && weatherSurface.x > 0)
            N = rainNormal(N, input.WorldPosition.xz, weatherSurface.z, weatherSurface.w, .18 * localWeather.x * exposure * saturate(N.y));
        float f=.02+.98*pow(1-saturate(dot(N,V)),5);
        float3 R=reflect(-V,N);
        float3 sky=environmentSettings.x>0?EnvironmentAtlas.SampleLevel(EnvironmentSampler,EnvironmentUV(R,1,environmentSettings.y),0).rgb*environmentSettings.x:
            lerp(float3(.14,.3,.42),float3(.55,.74,.92),saturate(R.y));
        if(airSun.w>0) sky=lerp(sky,airGradient(R,airHorizon.rgb,airZenith.rgb),environmentSettings.z);
        float3 L=N, sunlight=0;
        for(int i=0;i<lightCount.x;++i) {
            if(lights[i].colorKind.w==0 && lights[i].directionIntensity.w>0 && dot(lights[i].directionIntensity.xyz,lights[i].directionIntensity.xyz)>0) {
                L=normalize(lights[i].directionIntensity.xyz);
                sunlight=lights[i].directionIntensity.w*lights[i].colorKind.rgb;
                break;
            }
        }
        float gloss=pow(saturate(dot(reflect(-L,N),V)),waterSettings.z>0?210:80);
        // Keep the authored surface beneath Fresnel, depth absorption and crest foam.
        float3 pigment=spritePhase.w>=0 ? color.rgb : float3(.012,.12,.15);
        color.rgb=lerp(lerp(1,airZenith.w,environmentSettings.z)*pigment*(.45+.55*saturate(dot(N,L))),sky,f)+gloss*sunlight*.35;
        if(waterSettings.x>1) {
            // Vertex alpha holds normalized bathymetry. Refraction limits the
            // underwater path angle even when the camera looks along the surface.
            float depth=(waterSettings.x-1)*input.Color.a;
            float path=depth*rsqrt(max(.44,1-(1-pow(saturate(dot(N,V)),2))*.56));
            float3 transmission=exp(-path*float3(1.48,.72,.43));
            float shade=visibility(input.WorldPosition,saturate(dot(N,L)),shadowSettings.x>=0?cascadeIndex(input.WorldPosition):-1,receiverDx,receiverDy);
            float3 bed=float3(.20,.154,.086);
            float3 diffuse=lerp(spritePhase.w>=0 ? pigment : float3(.009,.059,.057),bed,transmission);
            float3 light=lerp(1,.22*airZenith.w+sunlight*(shade*saturate(L.y)*.50),environmentSettings.z);
            color.rgb=lerp(diffuse*light,sky,f)+gloss*sunlight*shade*.35;
        }
        color.rgb=lerp(color.rgb,float3(.8,.92,.95),saturate(input.Shade*waterSettings.y));
    }
    if(shadowSettings.x>=0 && shadowSettings.w>0) {
        int c=cascadeIndex(input.WorldPosition);
        if(shadowSettings.w<1.5) color.rgb*= c==0?float3(1,.35,.35):(c==1?float3(.35,1,.35):float3(.35,.35,1));
        else color.rgb=visibility(input.WorldPosition,1,c,receiverDx,receiverDy);
    }
#endif
    if(spriteLighting.y>0) {
        float warmth=smoothstep(.08,.36,sqrt(texel.r)-sqrt(texel.b));
        color.rgb+=float3(1,.49,.085)*spriteLighting.y*warmth;
    }
    if(spriteLighting.x>0) {
        float value=dot(sqrt(max(color.rgb,0)),float3(.65,.26,.09));
        float3 cool=value*float3(.78,.94,1.1)+float3(.035,.05,.073);
        color.rgb=lerp(color.rgb,cool*cool,spriteLighting.x);
    }
    if (parameters.x == 1 && color.a < parameters.y) discard;
    if (parameters.x != 2) color.a = 1;
#ifndef BASIC_MATERIAL
    if(airSun.w>0) color.rgb=airFog(color.rgb,input.WorldPosition,cameraPosition.xyz,airHorizon);
    if(environmentSettings.w>0 && parameters.x!=2) color.a=0; // Tag visible water in the intermediate scene target.
#endif
    return color;
}
