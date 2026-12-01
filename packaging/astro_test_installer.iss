; ASTRO-TEST Windows Installer Script (Inno Setup 6)
; Builds a single-file ASTRO-TEST-Setup.exe from the PyInstaller standalone bundle.
; Installs per-user into %LOCALAPPDATA%\Programs\ASTRO-TEST (no Admin required)
; and creates Desktop & Start Menu shortcuts.

#ifndef MyAppVersion
  #define MyAppVersion "0.1.0"
#endif

#ifndef SourceDir
  #define SourceDir "..\dist\standalone\ASTRO-TEST"
#endif

#ifndef OutputDir
  #define OutputDir "..\dist\installer"
#endif

[Setup]
AppId={{9C2E8D4F-4E47-4B8F-9A4B-7D31C9B2A801}
AppName=ASTRO-TEST
AppVersion={#MyAppVersion}
AppVerName=ASTRO-TEST {#MyAppVersion}
AppPublisher=Pratik Jawale
AppPublisherURL=https://github.com/pratikjawale-codes/Astro-Test
AppSupportURL=https://github.com/pratikjawale-codes/Astro-Test/issues
DefaultDirName={localappdata}\Programs\ASTRO-TEST
DefaultGroupName=ASTRO-TEST
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={#OutputDir}
OutputBaseFilename=ASTRO-TEST-Setup
SetupIconFile=..\assets\astro_test_icon.ico
UninstallDisplayIcon={app}\ASTRO-TEST.exe
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ASTRO-TEST"; Filename: "{app}\ASTRO-TEST.exe"; IconFilename: "{app}\assets\astro_test_icon.ico"; WorkingDir: "{app}"
Name: "{group}\Uninstall ASTRO-TEST"; Filename: "{uninstallexe}"
Name: "{autodesktop}\ASTRO-TEST"; Filename: "{app}\ASTRO-TEST.exe"; IconFilename: "{app}\assets\astro_test_icon.ico"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\ASTRO-TEST.exe"; Description: "{cm:LaunchProgram,ASTRO-TEST}"; Flags: nowait postinstall skipifsilent
