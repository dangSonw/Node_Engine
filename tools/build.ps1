param(
    [string]$Project = "examples/core_demo/project.json",
    [string]$BuildDirectory = "build"
)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Push-Location $root
try {
    & "$root\.venv\Scripts\python.exe" -m tools.build --project $Project --build-directory $BuildDirectory
    if ($LASTEXITCODE -ne 0) { throw "Engine build failed" }
} finally {
    Pop-Location
}
