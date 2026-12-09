; Makes the Windows installer from the files in app\, with Inno Setup. See .github/workflows/windows.yml.
#define Version GetEnv("VERSION")

[Setup]
AppId={{BD48E7A4-0108-4564-B9C7-A3E76760050B}
AppName=Media Downloader
AppVersion={#Version}
AppVerName=Media Downloader
AppPublisher=Azure Innovation by Benjamin Zheng
AppPublisherURL=https://github.com/ZBen3/Media-Downloader
; The app checks these two before it installs an update. Versions up to 1.80.1 expect the old name.
VersionInfoProductName=Spotify Downloader
VersionInfoProductTextVersion={#Version}
VersionInfoVersion={#Version}
; Only for this user, so no administrator is needed, also not for updates.
PrivilegesRequired=lowest
; The old name, so an update replaces the app instead of adding a second one.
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
Type: files; Name: "{userprograms}\Spotify Downloader.lnk"
Type: files; Name: "{userdesktop}\Spotify Downloader.lnk"

[Files]
Source: "app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[UninstallDelete]
Type: filesandordirs; Name: "{app}\lib"

[Icons]
Name: "{userprograms}\Media Downloader"; Filename: "{app}\pythonw.exe"; Parameters: """{app}\app.py"""; IconFilename: "{app}\icon.ico"; AppUserModelID: "AzureInnovation.SpotifyDownloader"
Name: "{userdesktop}\Media Downloader"; Filename: "{app}\pythonw.exe"; Parameters: """{app}\app.py"""; IconFilename: "{app}\icon.ico"; AppUserModelID: "AzureInnovation.SpotifyDownloader"; Check: WantsDesktopShortcut

[Run]
Filename: "{app}\pythonw.exe"; Parameters: """{app}\app.py"""; Description: "Open Media Downloader"; Flags: postinstall nowait skipifsilent
Filename: "{app}\pythonw.exe"; Parameters: """{app}\app.py"""; Flags: nowait; Check: WizardSilent

[Code]
function OpenProcess(Access: LongWord; Inherit: LongBool; Id: LongWord): THandle; external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Handle: THandle; Milliseconds: LongWord): LongWord; external 'WaitForSingleObject@kernel32.dll stdcall';

var
  DesktopShortcut: Boolean;

function WantsDesktopShortcut: Boolean;
begin
  Result := DesktopShortcut;
end;

// An update starts while the app is still closing.
function InitializeSetup: Boolean;
var
  App: THandle;
begin
  App := OpenProcess($100000, False, StrToIntDef(ExpandConstant('{param:WAITFOR|0}'), 0));
  if App <> 0 then
    WaitForSingleObject(App, 60000);
  // Updating doesn't bring back a desktop shortcut the user has deleted. Checked here, before the old one is removed.
  DesktopShortcut := (ExpandConstant('{param:WAITFOR|}') = '') or FileExists(ExpandConstant('{userdesktop}\Media Downloader.lnk'))
    or FileExists(ExpandConstant('{userdesktop}\Spotify Downloader.lnk'));
  Result := True;
end;
