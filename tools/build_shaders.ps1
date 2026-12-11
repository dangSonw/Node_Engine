param([string]$Dxc = "$env:LOCALAPPDATA\Programs\dxc-1.9.2609\bin\x64\dxc.exe")
$ErrorActionPreference = 'Stop'
$shaderRoot = Join-Path (Split-Path $PSScriptRoot -Parent) 'runtime/shaders'
& $Dxc -spirv '-fspv-target-env=vulkan1.2' '-fspv-extension=SPV_KHR_ray_query' -T cs_6_5 -E main -Fo (Join-Path $shaderRoot 'RayQuery.comp.spv') (Join-Path $shaderRoot 'RayQuery.comp.hlsl')
if ($LASTEXITCODE -ne 0) { throw 'Ray query compilation failed' }
foreach ($shader in @('Atmosphere','MinDepth','Reflection','Post','EffectVolume')) {
    & $Dxc -spirv '-fspv-target-env=vulkan1.0' -T ps_6_0 -E main -Fo (Join-Path $shaderRoot "$shader.frag.spv") (Join-Path $shaderRoot "$shader.frag.hlsl")
    if ($LASTEXITCODE -ne 0) { throw "$shader compilation failed" }
}
foreach ($shader in @('Mesh', 'UiComposite', 'EditorGrid', 'Sky', 'Shadow', 'Mirror', 'EffectSprite')) {
foreach ($stage in @(@('vert', 'vs_6_0'), @('frag', 'ps_6_0'))) {
    & $Dxc -spirv '-fspv-target-env=vulkan1.0' -T $stage[1] -E main `
        -Fo (Join-Path $shaderRoot "$shader.$($stage[0]).spv") (Join-Path $shaderRoot "$shader.$($stage[0]).hlsl")
    if ($LASTEXITCODE -ne 0) { throw 'Shader compilation failed' }
}
}
