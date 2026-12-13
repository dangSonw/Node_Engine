#include <windows.h>
#include <filesystem>
#include <string>
#include <vector>

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR arguments, int) {
    std::vector<wchar_t> buffer(32768);
    DWORD length = GetModuleFileNameW(nullptr, buffer.data(), static_cast<DWORD>(buffer.size()));
    if (!length || length >= buffer.size()) return 1;
    const auto root = std::filesystem::path(buffer.data()).parent_path();
    const auto update = root / L".nodeengine-installing";
    if (GetFileAttributesW(update.c_str()) != INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(nullptr, L"NodeEngine Setup has not finished. Wait for it to finish or rerun "
                    L"Setup in the same folder if installation was interrupted.",
                    L"NodeEngine", MB_ICONWARNING);
        return 1;
    }
    const auto python = root / L"python" / L"pythonw.exe";
    std::wstring command = L"\"" + python.wstring() + L"\" -B -m editor.main ";
    command += arguments;
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION child{};
    if (!CreateProcessW(python.c_str(), command.data(), nullptr, nullptr, FALSE, 0,
                        nullptr, root.c_str(), &startup, &child)) {
        MessageBoxW(nullptr, L"Cannot launch the bundled Python runtime. Please rerun NodeEngine Setup.",
                    L"NodeEngine", MB_ICONERROR);
        return 1;
    }
    CloseHandle(child.hThread);
    CloseHandle(child.hProcess);
    return 0;
}
