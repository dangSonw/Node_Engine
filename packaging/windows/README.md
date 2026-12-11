# Rebuild the Windows x64 installer

The installer embeds CPython, the NodeEngine editor, example projects, native preview executables, shaders, license notices and native library sources. At installation it downloads the original Python wheels over HTTPS and verifies the SHA-256 digest of every archive. The Live App Designer option installs Qt WebEngine and Qt Addons. The editor loads them when the Designer opens. The optional native build tools use the same verification. The editor and ordinary preview sessions can run offline after setup. Installing the Android SDK is a separate step.

For a repeat or disconnected installation, you may place verified archives in a `downloads` folder beside the installer. Use the URLs and SHA-256 digests in `wheels.json`, `designer-wheels.json` and `toolchains.json`. Name each wheel with the same basename and a `.zip` extension. The toolchain archives use the filenames in their manifest. Setup verifies cached files just as it does its downloads.

## Build from the tag

1. Use the 1.7.0 source tree on Windows x64 with its matching native dependencies. For a published build, get the tag and `NodeEngine-1.7.0-native-deps.zip` from [GitHub Releases](https://github.com/dangSonw/Node_Engine/releases). Verify the archive against that release's `SHA256SUMS.txt`, then extract it at the repository root, preserving the `deps/` prefix.
2. Create `.venv` with CPython 3.13 x64 and install `requirements-lock.txt`. Install CMake 3.30 or newer, Ninja, LLVM-MinGW UCRT x64, and Inno Setup 7.1.1. See [dependency provenance](../../docs/dependencies.md) and [the Windows build workflow](../../tools/build.ps1).
3. Build the shared native preview with `tools/build.ps1` or the equivalent CMake command on your toolchain. Ensure `build/runtime-build.json` matches the current sources. Use a fresh staging directory for each installer.
4. Run the following from the repository root in PowerShell, with the compiler tools on PATH.

```powershell
$release = Join-Path $PWD '.work\release-1.7.0'
$stage = Join-Path $release 'stage'
.\.venv\Scripts\python packaging/windows/stage.py $stage $release
ISCC.exe "/DStage=$stage" "/DOutput=$release" packaging/windows/setup.iss
```

The EXE and native dependency ZIP appear in the release directory. The staging script verifies the CPython download and the native preview fingerprint. Wheel URLs and checksums in this directory target CPython 3.13 on Windows x64. The installer uses the current user's LocalAppData and supports uninstallation in Windows Settings. Store editable projects in Documents or another directory you own.

The sample native Android APK uses the debug signing configuration and targets arm64-v8a and x86_64. Consult the [Android packaging guide](../../docs/app-layouts.md) for prerequisites.
