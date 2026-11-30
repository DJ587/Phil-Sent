; Inno Setup script for the desktop application (PHASE_C.md 6, UI_SPEC.md "Packaging").
; Per-user install, no administrator rights (respondents in offices often cannot elevate),
; Start menu shortcut, uninstaller. Compiled by packaging/build.py, which passes the defines
; below from app/constants.py so the application name lives in one place.
;
; The application never writes to its installation directory; its settings, logs and user
; lexicons live in %LOCALAPPDATA%\<AppName>\, which the uninstaller leaves in place.

#ifndef AppName
  #define AppName "Phil-Sent"
#endif
#ifndef AppDisplayName
  #define AppDisplayName "Phil-Sent"
#endif
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef AppPublisher
  #define AppPublisher "Thesis team"
#endif
#ifndef SourceDir
  #define SourceDir "dist\" + AppName
#endif

[Setup]
AppId={{6F3B2C1E-8D4A-4E7B-9A51-2C7D0E9B4F13}
AppName={#AppDisplayName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppDisplayName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename={#AppName}-setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppName}.exe
UninstallDisplayName={#AppDisplayName}

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppDisplayName}"; Filename: "{app}\{#AppName}.exe"
Name: "{autoprograms}\Uninstall {#AppDisplayName}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\{#AppName}.exe"; Description: "Open {#AppDisplayName}"; Flags: nowait postinstall skipifsilent
