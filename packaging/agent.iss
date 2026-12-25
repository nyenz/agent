; Nyenz Automation Agent installer (Inno Setup 6).   iscc /DAppVersion=1.0.0 packaging\agent.iss
;
; - For this Windows user only: no admin password.
; - Same AppId and folder as the older version (called FanOut inside), so it replaces it. Personal data is in %APPDATA% and is never touched.
; - AN UPDATE CAN'T BREAK THE APP: the version you have is copied aside first, the new one must pass its own test,
;   and if it doesn't, the old one is put back.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{D2FA2C88-CEE7-4B59-8246-7428311F35C0}
AppName=Nyenz Automation Agent
AppVersion={#AppVersion}
AppVerName=Nyenz Automation Agent {#AppVersion}
AppPublisher=Nyenz
AppPublisherURL=https://github.com/nyenz/agent
AppSupportURL=https://github.com/nyenz/agent/issues
DefaultDirName={localappdata}\Programs\FanOut
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=FanOut-Setup-{#AppVersion}
SetupIconFile=icons\agent.ico
UninstallDisplayIcon={app}\NyenzAgent.exe
UninstallDisplayName=Nyenz Automation Agent
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=force
CloseApplicationsFilter=*.exe
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.18362
VersionInfoVersion={#AppVersion}
VersionInfoProductName=Nyenz Automation Agent

[Tasks]
Name: "desktopicon"; Description: "Put a Nyenz Automation Agent shortcut on my Desktop"; GroupDescription: "Shortcuts:"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\engine"
Type: files; Name: "{app}\FanOut.exe"
Type: files; Name: "{autoprograms}\FanOut.lnk"
Type: files; Name: "{autodesktop}\FanOut.lnk"
Type: files; Name: "{autoprograms}\Nyenz Agent.lnk"
Type: files; Name: "{autodesktop}\Nyenz Agent.lnk"

[Files]
Source: "..\dist\NyenzAgent\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Nyenz Automation Agent"; Filename: "{app}\NyenzAgent.exe"; Comment: "Works your screen, windows and chats for you"
Name: "{autodesktop}\Nyenz Automation Agent"; Filename: "{app}\NyenzAgent.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\NyenzAgent.exe"; Description: "Open Nyenz Automation Agent now"; Flags: nowait postinstall skipifsilent; Check: NewVersionWorks

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{localappdata}\Programs\FanOut.previous"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "NyenzAgent"; ValueType: none; Flags: uninsdeletevalue dontcreatekey

[Code]
var
  HadOld, Works: Boolean;

function Previous: String;
begin
  Result := ExpandConstant('{localappdata}\Programs\FanOut.previous');
end;

function NewVersionWorks: Boolean;
begin
  Result := Works;
end;

function CopyTree(Source, Target: String): Boolean;
var
  Code: Integer;
begin
  { robocopy: exit codes below 8 mean it worked }
  Result := Exec(ExpandConstant('{sys}\robocopy.exe'), '"' + Source + '" "' + Target + '" /MIR /R:5 /W:1 /NFL /NDL /NJH /NJS /NP', '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code < 8);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code, I: Integer;
begin
  Result := '';
  { the app and its engine close first; a task keeps its place and goes on afterwards }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM NyenzAgent.exe /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM FanOut.exe /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(800);
  HadOld := FileExists(ExpandConstant('{app}\NyenzAgent.exe')) or FileExists(ExpandConstant('{app}\FanOut.exe'));
  if HadOld then
  begin
    for I := 1 to 3 do
    begin
      if CopyTree(ExpandConstant('{app}'), Previous) then
        Exit;
      Sleep(1500);
    end;
    Result := 'A safety copy of the version you have could not be made, so nothing was changed. Free some space and try again.';
  end;
end;

procedure OpenAgain;
var
  Mode, Name, Params: String;
  Code: Integer;
begin
  Mode := ExpandConstant('{param:relaunch|0}');
  if not WizardSilent or (Mode = '0') then
    Exit;
  Name := ExpandConstant('{app}\NyenzAgent.exe');
  if not FileExists(Name) then
    Name := ExpandConstant('{app}\FanOut.exe');
  Params := '';
  if Mode = '2' then
    Params := '--background';
  Exec(Name, Params, '', SW_SHOWNORMAL, ewNoWait, Code);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Code: Integer;
begin
  if CurStep <> ssPostInstall then
    Exit;
  Works := Exec(ExpandConstant('{app}\NyenzAgent.exe'), '--self-test', '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
  if (not Works) and HadOld then
  begin
    CopyTree(Previous, ExpandConstant('{app}'));
    SaveStringToFile(ExpandConstant('{app}\update-went-back.txt'), '{#AppVersion}', False);
    if not WizardSilent then
      MsgBox('The new version did not pass its test on this computer, so your old version was put back. Nothing was lost.', mbInformation, MB_OK);
  end
  else if not Works and not WizardSilent then
    MsgBox('Nyenz Automation Agent was installed but could not pass its own test. Run Windows Update, then install it again.', mbError, MB_OK);
  OpenAgain;
end;
