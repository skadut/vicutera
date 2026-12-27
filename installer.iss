; Inno Setup script. build.bat runs it. Installs for one user, so Windows does not ask for an administrator.
[Setup]
AppId={{6E1F3B0C-6C0B-4B53-9C6A-2F6A1D8E7C41}
AppName=Vicutera
AppVersion=0.2.0
AppPublisher=Vicutera
DefaultDirName={localappdata}\Programs\Vicutera
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
; desktop.py holds this while it runs, so an update or removal asks to close Vicutera and nothing unsaved is lost.
AppMutex=Vicutera
CloseApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
SetupIconFile=static\logo.ico
UninstallDisplayIcon={app}\Vicutera.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
OutputDir=dist
OutputBaseFilename=Vicutera-Setup

[Tasks]
Name: window; Description: "In its own window (recommended)"; GroupDescription: "Open Vicutera:"; Flags: exclusive
Name: browser; Description: "In the web browser"; GroupDescription: "Open Vicutera:"; Flags: exclusive unchecked
Name: desktopicon; Description: "Put an icon on the desktop"; GroupDescription: "Shortcut:"

[InstallDelete]
; Parts of an older version must not stay beside the new ones. Tags and edits are in another folder.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\Vicutera\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Vicutera"; Filename: "{app}\Vicutera.exe"; Tasks: window
Name: "{autoprograms}\Vicutera"; Filename: "{app}\Vicutera.exe"; Parameters: "--browser"; Tasks: browser
Name: "{autodesktop}\Vicutera"; Filename: "{app}\Vicutera.exe"; Tasks: desktopicon and window
Name: "{autodesktop}\Vicutera"; Filename: "{app}\Vicutera.exe"; Parameters: "--browser"; Tasks: desktopicon and browser

[Run]
Filename: "{app}\Vicutera.exe"; Description: "Start Vicutera"; Flags: nowait postinstall skipifsilent; Tasks: window
Filename: "{app}\Vicutera.exe"; Parameters: "--browser"; Description: "Start Vicutera"; Flags: nowait postinstall skipifsilent; Tasks: browser
