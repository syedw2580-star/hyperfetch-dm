; Inno Setup Script for HyperFetch DM

[Setup]
AppId={{7B6F5C1E-9E4C-4B6A-A8D2-4F7C1E9D2A01}
AppName=HyperFetch DM
AppVersion=2.0.0
AppPublisher=HyperFetch
DefaultDirName={autopf}\HyperFetch DM
DefaultGroupName=HyperFetch DM
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=dist
OutputBaseFilename=HyperFetch-DM-Setup
SetupIconFile=assets\hyperfetch.ico
UninstallDisplayIcon={app}\HyperFetch DM.exe
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "dist\HyperFetch DM\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\HyperFetch DM"; Filename: "{app}\HyperFetch DM.exe"
Name: "{group}\Browser Extension Folder"; Filename: "{app}\extension"
Name: "{group}\Uninstall HyperFetch DM"; Filename: "{uninstallexe}"
Name: "{autodesktop}\HyperFetch DM"; Filename: "{app}\HyperFetch DM.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\HyperFetch DM.exe"; Description: "{cm:LaunchProgram,HyperFetch DM}"; Flags: nowait postinstall skipifsilent
