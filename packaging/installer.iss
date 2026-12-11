; Inno Setup 6 script for WALCOM one-click Windows installer
; Supports optional Authenticode signing: pass /DSignCmd="signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $f"

#define MyAppName "WALCOM"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "WALCOM TECH AI"
#define MyAppExeName "WALCOM.exe"

[Setup]
AppId={{8D6E41A9-71D2-4F55-9D31-5A8A9E7C4001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppCopyright=© 2026 WALCOM TECH AI. All rights reserved.
VersionInfoCompany=WALCOM TECH AI
VersionInfoDescription=WALCOM™ — Voice Control for Your Entire PC
VersionInfoVersion={#MyAppVersion}.0
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=WALCOM-Setup-{#MyAppVersion}
SetupIconFile=walcom.ico
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
#ifdef SignCmd
SignTool=default {#SignCmd}
SignedUninstaller=yes
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\WALCOM\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\WALCOM\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
