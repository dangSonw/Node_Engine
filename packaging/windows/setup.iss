#ifndef Stage
  #error Pass /DStage=... and /DOutput=... when building.
#endif

[Setup]
AppId=dangSonw.NodeEngine
AppName=NodeEngine
AppVersion=1.5.0
AppPublisher=Đặng Ngọc Sơn
AppPublisherURL=https://github.com/dangSonw/Node_Engine
AppSupportURL=https://github.com/dangSonw/Node_Engine/issues
AppUpdatesURL=https://github.com/dangSonw/Node_Engine/releases
VersionInfoVersion=1.5.0.0
DefaultDirName={localappdata}\Programs\NodeEngine
DefaultGroupName=NodeEngine
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableProgramGroupPage=yes
AllowNoIcons=yes
UsePreviousTasks=no
UninstallDisplayIcon={app}\NodeEngine.exe
SetupIconFile={#Stage}\editor\assets\NodeEngine.ico
LicenseFile={#Stage}\LICENSE
OutputDir={#Output}
OutputBaseFilename=NodeEngine-1.5.0-Windows-x64-Setup
Compression=lzma2/fast
SolidCompression=yes
ArchiveExtraction=full
WizardStyle=modern

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

Name: designer; Description: "Install Live App Designer (164 MiB download)"
Name: nativebuild; Description: "Install Windows C++ build tools (230 MiB download)"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs
#include AddBackslash(Output) + "wheels.iss"

[Icons]
Name: "{group}\NodeEngine"; Filename: "{app}\NodeEngine.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\NodeEngine"; Filename: "{app}\NodeEngine.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\NodeEngine.exe"; Description: "Open NodeEngine"; Flags: postinstall nowait skipifsilent
