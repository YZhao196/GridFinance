; Inno Setup script for the GridFinance Windows app.
; Per-user install: no administrator prompt, and the data folder beside the executable is
; writable. The uninstaller removes only files it installed, so data\ survives uninstall.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{4aeef827-beb6-4fe1-a4aa-be5640b9cbf6}
AppName=GridFinance
AppVersion={#AppVersion}
AppVerName=GridFinance {#AppVersion}
AppPublisher=Yong Zhao
AppPublisherURL=https://github.com/YZhao196/GridFinance
AppSupportURL=https://github.com/YZhao196/GridFinance
DefaultDirName={localappdata}\Programs\GridFinance
DefaultGroupName=GridFinance
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=GridFinance-{#AppVersion}-setup
SetupIconFile=GridFinance.ico
UninstallDisplayIcon={app}\GridFinance.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "..\dist\GridFinance\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\CHANGELOG.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\PRIVACY.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\TERMS.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\licenses\*"; DestDir: "{app}\licenses"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\GridFinance"; Filename: "{app}\GridFinance.exe"
Name: "{group}\Uninstall GridFinance"; Filename: "{uninstallexe}"
Name: "{autodesktop}\GridFinance"; Filename: "{app}\GridFinance.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\GridFinance.exe"; Description: "Launch GridFinance"; Flags: nowait postinstall skipifsilent
