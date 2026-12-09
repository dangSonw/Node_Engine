# Rebuild the Windows x64 installer

The installer embeds CPython, the NodeEngine editor, example projects, native preview executables, shaders, license notices and native library sources. At installation it downloads the original Python wheels over HTTPS and verifies the SHA-256 digest of every archive. The optional native build tools use the same verification. The editor and ordinary preview sessions can run offline after setup. Installing the Android SDK is a separate step.

For a repeat or disconnected installation, you may place verified archives in a `downloads` folder beside the installer. Use the URLs and SHA-256 digests in `wheels.json` and `toolchains.json`. Name each wheel with the same basename and a `.zip` extension. The toolchain archives use the filenames in their manifest. Setup verifies cached files just as it does its downloads.

## Build from the tag

1. Check out `v1.0.0` on Windows x64. Extract [NodeEngine-1.0.0-native-deps.zip](https://github.com/dangSonw/Node_Engine/releases/download/v1.0.0/NodeEngine-1.0.0-native-deps.zip) at the repository root, preserving the `deps/` prefix. Verify downloads against `SHA256SUMS.txt` in the release.
2. Create `.venv` with CPython 3.13 x64 and install `requirements-lock.txt`. Install CMake 3.30 or newer, Ninja, LLVM-MinGW UCRT x64, and Inno Setup 7.1.1. See [dependency provenance](../../docs/dependencies.md) and [the Windows build workflow](../../tools/build.ps1).
3. Build the shared native preview with `tools/build.ps1` or the equivalent CMake command on your toolchain. Ensure `build/runtime-build.json` matches the current sources. Use a fresh staging directory for each installer.
4. Run the following from the repository root in PowerShell, with the compiler tools on PATH.

```powershell
$release = Join-Path $PWD '.work\release-1.0.0'
$stage = Join-Path $release 'stage'
.\.venv\Scripts\python packaging/windows/stage.py $stage $release
ISCC.exe "/DStage=$stage" "/DOutput=$release" packaging/windows/setup.iss
```

The EXE and native dependency ZIP appear in the release directory. The staging script verifies the CPython download and the native preview fingerprint. Wheel URLs and checksums in this directory target CPython 3.13 on Windows x64. The installer uses the current user's LocalAppData and supports uninstallation in Windows Settings. Store editable projects in Documents or another directory you own.

The sample native Android APK uses the debug signing configuration and targets arm64-v8a and x86_64. Consult the [Android packaging guide](../../docs/app-layouts.md) for prerequisites.
