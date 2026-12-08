; Makes the Windows installer from the files in app\, with Inno Setup. See .github/workflows/windows.yml.
#define Version GetEnv("VERSION")

[Setup]
AppId={{BD48E7A4-0108-4564-B9C7-A3E76760050B}
AppName=Spotify Downloader
AppVersion={#Version}
AppVerName=Spotify Downloader
AppPublisher=Azure Innovation by Benjamin Zheng
AppPublisherURL=https://github.com/Benjamin-Zheng03/spotify-downloader
; The app checks these two before it installs an update.
VersionInfoProductName=Spotify Downloader
VersionInfoProductTextVersion={#Version}
VersionInfoVersion={#Version}
; Only for this user, so no administrator is needed, also not for updates.
PrivilegesRequired=lowest
DefaultDirName={userpf}\Spotify Downloader
; Updating empties a folder inside this one, so it has to be the app's own.
DisableDirPage=yes
UsePreviousAppDir=no
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
AppMutex=AzureInnovation.SpotifyDownloader
CloseApplications=no
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\icon.ico
WizardStyle=modern
SolidCompression=yes
OutputBaseFilename=Spotify.Downloader.Windows

[InstallDelete]
Type: filesandordirs; Name: "{app}\lib"

[Files]
Source: "app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[UninstallDelete]
Type: filesandordirs; Name: "{app}\lib"

[Icons]
Name: "{userprograms}\Spotify Downloader"; Filename: "{app}\pythonw.exe"; Parameters: """{app}\app.py"""; IconFilename: "{app}\icon.ico"; AppUserModelID: "AzureInnovation.SpotifyDownloader"
Name: "{userdesktop}\Spotify Downloader"; Filename: "{app}\pythonw.exe"; Parameters: """{app}\app.py"""; IconFilename: "{app}\icon.ico"; AppUserModelID: "AzureInnovation.SpotifyDownloader"; Check: WantsDesktopShortcut

[Run]
Filename: "{app}\pythonw.exe"; Parameters: """{app}\app.py"""; Description: "Open Spotify Downloader"; Flags: postinstall nowait skipifsilent
Filename: "{app}\pythonw.exe"; Parameters: """{app}\app.py"""; Flags: nowait; Check: WizardSilent

[Code]
function OpenProcess(Access: LongWord; Inherit: LongBool; Id: LongWord): THandle; external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Handle: THandle; Milliseconds: LongWord): LongWord; external 'WaitForSingleObject@kernel32.dll stdcall';

// Updating doesn't bring back a desktop shortcut the user has deleted.
function WantsDesktopShortcut: Boolean;
begin
  Result := (ExpandConstant('{param:WAITFOR|}') = '') or FileExists(ExpandConstant('{userdesktop}\Spotify Downloader.lnk'));
end;

// An update starts while the app is still closing.
function InitializeSetup: Boolean;
var
  App: THandle;
begin
  App := OpenProcess($100000, False, StrToIntDef(ExpandConstant('{param:WAITFOR|0}'), 0));
  if App <> 0 then
    WaitForSingleObject(App, 60000);
  Result := True;
end;
