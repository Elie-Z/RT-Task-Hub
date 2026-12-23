; Windows installer (Inno Setup 6). Compiled by build.ps1, which passes AppVersion.
;
; Installs for the current user, without administrator rights, so the launcher can
; update the program files later. User data is in %LOCALAPPDATA%\RT Task Hub, which
; is never touched here: not when installing, upgrading or uninstalling.

#define AppName "RT Task Hub"
#define Launcher "RT Task Hub.exe"

[Setup]
; Identifies the application to Windows. Never change it.
AppId={{2C4E7C3C-111F-4E16-B0C0-41D10BAA615A}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Elie-Z
AppPublisherURL=https://github.com/Elie-Z/RT-Task-Hub
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\build\icon.ico
UninstallDisplayIcon={app}\{#Launcher}
UninstallDisplayName={#AppName}
OutputDir=..\dist\release
OutputBaseFilename=RT-Task-Hub-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"

[InstallDelete]
; Program files of other versions. The launcher always uses the newest one it finds.
Type: filesandordirs; Name: "{app}\app"

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
; The ID matches the one the application sets, so that pinning its window to the
; taskbar pins this shortcut (the launcher) and not a version-specific program.
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#Launcher}"; AppUserModelID: "RTTaskHub"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#Launcher}"; AppUserModelID: "RTTaskHub"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Launcher}"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Versions that the launcher installed later.
Type: filesandordirs; Name: "{app}\app"
