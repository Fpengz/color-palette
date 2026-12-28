; Packs the folder made by build.py into one installer. No administrator rights needed.
[Setup]
AppId={{6F0B8C52-3E1D-4B7A-9A64-2D5C1E8F7B30}
AppName=Chromix
AppVersion={#Version}
AppPublisher=Chromix
DefaultDirName={autopf}\Chromix
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=force
RestartApplications=no
SetupIconFile=chromix.ico
UninstallDisplayIcon={app}\chromix.ico
OutputDir={#Output}
OutputBaseFilename=Chromix-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[InstallDelete]
; An update must not leave old packages beside the new ones.
Type: filesandordirs; Name: "{app}\python"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autodesktop}\Chromix"; Filename: "{app}\Chromix.cmd"; WorkingDir: "{app}"; IconFilename: "{app}\chromix.ico"
Name: "{autoprograms}\Chromix"; Filename: "{app}\Chromix.cmd"; WorkingDir: "{app}"; IconFilename: "{app}\chromix.ico"

[Run]
Filename: "{app}\Chromix.cmd"; Description: "Start Chromix"; Flags: postinstall nowait skipifsilent shellexec

[UninstallDelete]
; Files Python wrote while running. The records are in the user's home folder and stay.
Type: filesandordirs; Name: "{app}\python"
