param([string]$Dxc = "$env:LOCALAPPDATA\Programs\dxc-1.9.2609\bin\x64\dxc.exe")
$ErrorActionPreference = 'Stop'
$shaderRoot = Join-Path (Split-Path $PSScriptRoot -Parent) 'runtime/shaders'
& $Dxc -spirv '-fspv-target-env=vulkan1.0' -T vs_6_0 -E main -Fo (Join-Path $shaderRoot 'Weather.vert.spv') (Join-Path $shaderRoot 'Weather.vert.hlsl')
if ($LASTEXITCODE -ne 0) { throw 'Weather shader compilation failed' }
& $Dxc -spirv '-fspv-target-env=vulkan1.0' -T cs_6_0 -E main -Fo (Join-Path $shaderRoot 'RigidSkin.comp.spv') (Join-Path $shaderRoot 'RigidSkin.comp.hlsl')
if ($LASTEXITCODE -ne 0) { throw 'Rigid skinning shader compilation failed' }
& $Dxc -spirv '-fspv-target-env=vulkan1.0' -DWEIGHTED_SKIN=1 -T cs_6_0 -E main -Fo (Join-Path $shaderRoot 'WeightedSkin.comp.spv') (Join-Path $shaderRoot 'RigidSkin.comp.hlsl')
if ($LASTEXITCODE -ne 0) { throw 'Weighted skinning shader compilation failed' }
& $Dxc -spirv '-fspv-target-env=vulkan1.0' -DWEIGHTED_SKIN=1 -DSTORAGE_SKIN=1 -T cs_6_0 -E main -Fo (Join-Path $shaderRoot 'StorageSkin.comp.spv') (Join-Path $shaderRoot 'RigidSkin.comp.hlsl')
if ($LASTEXITCODE -ne 0) { throw 'Storage skinning shader compilation failed' }
& $Dxc -spirv '-fspv-target-env=vulkan1.0' -DSKIN_BATCH=1 -T vs_6_0 -E main -Fo (Join-Path $shaderRoot 'SkinBatch.vert.spv') (Join-Path $shaderRoot 'Mesh.vert.hlsl')
if ($LASTEXITCODE -ne 0) { throw 'Skin batch shader compilation failed' }
& $Dxc -spirv '-fspv-target-env=vulkan1.0' -DSKIN_BATCH=1 -DTEMPORAL=1 -T vs_6_0 -E main -Fo (Join-Path $shaderRoot 'SkinMotion.vert.spv') (Join-Path $shaderRoot 'Mesh.vert.hlsl')
if ($LASTEXITCODE -ne 0) { throw 'Skin motion shader compilation failed' }
& $Dxc -spirv '-fspv-target-env=vulkan1.0' -DBASIC_MATERIAL=1 -T ps_6_0 -E main -Fo (Join-Path $shaderRoot 'Basic.frag.spv') (Join-Path $shaderRoot 'Mesh.frag.hlsl')
if ($LASTEXITCODE -ne 0) { throw 'Basic material shader compilation failed' }
& $Dxc -spirv '-fspv-target-env=vulkan1.0' -DBASIC_MATERIAL=1 -DTEMPORAL=1 -T ps_6_0 -E main -Fo (Join-Path $shaderRoot 'BasicMotion.frag.spv') (Join-Path $shaderRoot 'Mesh.frag.hlsl')
if ($LASTEXITCODE -ne 0) { throw 'Basic motion shader compilation failed' }
& $Dxc -spirv '-fspv-target-env=vulkan1.2' '-fspv-extension=SPV_KHR_ray_query' -T cs_6_5 -E main -Fo (Join-Path $shaderRoot 'RayQuery.comp.spv') (Join-Path $shaderRoot 'RayQuery.comp.hlsl')
if ($LASTEXITCODE -ne 0) { throw 'Ray query compilation failed' }
foreach ($shader in @('Atmosphere','MinDepth','Reflection','Post','Temporal','EffectVolume')) {
    & $Dxc -spirv '-fspv-target-env=vulkan1.0' -T ps_6_0 -E main -Fo (Join-Path $shaderRoot "$shader.frag.spv") (Join-Path $shaderRoot "$shader.frag.hlsl")
    if ($LASTEXITCODE -ne 0) { throw "$shader compilation failed" }
}
foreach ($stage in @(@('vert', 'vs_6_0'), @('frag', 'ps_6_0'))) {
    & $Dxc -spirv '-fspv-target-env=vulkan1.0' -DTEMPORAL=1 -T $stage[1] -E main `
        -Fo (Join-Path $shaderRoot "Motion.$($stage[0]).spv") (Join-Path $shaderRoot "Mesh.$($stage[0]).hlsl")
    if ($LASTEXITCODE -ne 0) { throw 'Motion shader compilation failed' }
}
foreach ($shader in @('Mesh', 'UiComposite', 'EditorGrid', 'Sky', 'Shadow', 'Mirror', 'EffectSprite')) {
foreach ($stage in @(@('vert', 'vs_6_0'), @('frag', 'ps_6_0'))) {
    & $Dxc -spirv '-fspv-target-env=vulkan1.0' -T $stage[1] -E main `
        -Fo (Join-Path $shaderRoot "$shader.$($stage[0]).spv") (Join-Path $shaderRoot "$shader.$($stage[0]).hlsl")
    if ($LASTEXITCODE -ne 0) { throw 'Shader compilation failed' }
}
}
