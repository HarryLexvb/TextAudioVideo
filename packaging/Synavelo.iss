#define AppName "Synavelo"
#ifndef AppVersion
  #error AppVersion must be supplied by build-release.ps1
#endif
#ifndef PublishDir
  #define PublishDir "publish"
#endif

[Setup]
AppId={{D0D7F0E2-5C26-4C5F-9D3E-4B8F0BBF6A42}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\Synavelo
DefaultGroupName=Synavelo
OutputDir=installer-output
OutputBaseFilename=Synavelo-Setup
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
UninstallDisplayName=Synavelo
Compression=lzma2
SolidCompression=yes

[Files]
Source: "{#PublishDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Synavelo"; Filename: "{app}\Synavelo.exe"
Name: "{autodesktop}\Synavelo"; Filename: "{app}\Synavelo.exe"; Tasks: desktopicon

[Tasks]
Name: desktopicon; Description: "Crear un acceso directo en el escritorio"; Flags: unchecked

[Run]
Filename: "{app}\Synavelo.exe"; Description: "Launch Synavelo"; Flags: nowait postinstall skipifsilent
