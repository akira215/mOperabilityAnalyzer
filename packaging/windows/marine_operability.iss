; Inno Setup recipe for the per-user Windows installer of Marine Operability
; Analysis.  packaging/make_release.py compiles it with ISCC after the portable
; bundle has been built and staged, passing the values below as /D defines; the
; #ifndef defaults let the file also be opened directly in the Inno Setup IDE.
;
; Two promises this recipe keeps:
;   * it installs for the current user only (PrivilegesRequired=lowest), so it
;     never asks for administrator rights: the files go under
;     %LOCALAPPDATA%\Programs and the uninstall entry under HKCU;
;   * it recognises an already installed version. A different (older) one is
;     uninstalled first - after asking, unless Setup runs silently - and Setup
;     refuses to continue if the user declines, rather than overwriting a running
;     install.
;
; The uninstaller itself and the "Apps & features" entry are created by Inno
; Setup; nothing has to be written by hand.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef StageDir
  #define StageDir "..\..\build\pyinstaller\stage"
#endif
#ifndef OutputDir
  #define OutputDir "..\..\releases"
#endif
#ifndef OutputBaseFilename
  #define OutputBaseFilename "MarineOperability-setup"
#endif
#ifndef IconFile
  #define IconFile "..\..\res\icons\app.ico"
#endif

; The Windows AppUserModelID the running application sets (APP_USER_MODEL_ID in
; gui/app/resources.py). It must be stamped on every shortcut that launches the
; app, otherwise Explorer draws its *default* task-bar icon; the same value is
; written to HKCU so the app can tell an installed build from the portable .zip.
#ifndef AppUserModelId
  #define AppUserModelId "MarineOperabilityAnalysis.GUI"
#endif

[Setup]
; One fixed AppId for every release: it is the identity Inno Setup uses to
; recognise an earlier install, and it names the uninstall key read in [Code].
; (A literal { is written as {{ so Inno does not read it as a constant.)
; Keep the GUID in step with the UninstallKey constant below.
AppId={{B7E6C0A1-3F2E-4C9D-8A11-2F5C7D9E4B60}
AppName=Marine Operability Analysis
AppVersion={#AppVersion}
AppVerName=Marine Operability Analysis {#AppVersion}
AppPublisher=Marine Operability Analysis
AppPublisherURL=https://github.com/akira215/mOperabilityAnalyzer
AppSupportURL=https://github.com/akira215/mOperabilityAnalyzer/issues
AppUpdatesURL=https://github.com/akira215/mOperabilityAnalyzer/releases
VersionInfoVersion={#AppVersion}
; {autopf} is %LOCALAPPDATA%\Programs for a per-user install.
DefaultDirName={autopf}\Marine Operability Analysis
; The Start Menu group is fixed, so there is no page asking for its name - but it
; has to be *named*: without DefaultGroupName the group is literally "(Default)",
; a folder nobody looks in.
DefaultGroupName=Marine Operability Analysis
DisableProgramGroupPage=yes
; Per-user install: no administrator rights and no elevation prompt.
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBaseFilename}
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\MarineOperability.exe
UninstallDisplayName=Marine Operability Analysis
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; The frozen bundle is a 64-bit build.
ArchitecturesAllowed=x64compatible
; Let Restart Manager offer to close a running copy before files are replaced,
; but never restart it behind the user's back.
CloseApplications=yes
RestartApplications=no
; Reuse the folder a previous install picked.
UsePreviousAppDir=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; The frozen bundle: executable, Qt, numpy/pandas and the C++ core.
Source: "{#StageDir}\MarineOperability\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; The licence and the note that the portable zip carries as well.
Source: "{#StageDir}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "{#StageDir}\README.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Both shortcuts that launch the app carry the AppUserModelID, so the task bar
; resolves the button's icon from the shortcut (see resources.py). The
; uninstaller shortcut is not our process and keeps no id.
Name: "{group}\Marine Operability Analysis"; Filename: "{app}\MarineOperability.exe"; AppUserModelID: "{#AppUserModelId}"
Name: "{group}\{cm:UninstallProgram,Marine Operability Analysis}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Marine Operability Analysis"; Filename: "{app}\MarineOperability.exe"; Tasks: desktopicon; AppUserModelID: "{#AppUserModelId}"

[Registry]
; The runtime reads this value (resources._installed_with_shortcut) to know that
; an installer-created shortcut carrying APP_USER_MODEL_ID exists, so it may set
; the explicit id and the task bar shows our icon. The portable .zip has no such
; marker and falls back to the executable's embedded icon. Per-user (HKCU, no
; elevation) and removed on uninstall.
Root: HKCU; Subkey: "Software\Marine Operability Analysis"; ValueType: string; ValueName: "AppUserModelID"; ValueData: "{#AppUserModelId}"; Flags: uninsdeletekey

[Run]
Filename: "{app}\MarineOperability.exe"; Description: "{cm:LaunchProgram,Marine Operability Analysis}"; Flags: nowait postinstall skipifsilent

[Code]
{ A message that runs over several lines needs a line break between them. It is
  spelled once, here: a continuation line may not begin with #13, because the
  preprocessor reads a leading # as a directive of its own and stops the compile
  with "Unknown preprocessor directive". }
const
  NewLine = #13#10;

{ The per-user uninstall key Inno Setup writes for the AppId above. }
function QueryUninstallValue(const Name: String; var Value: String): Boolean;
begin
  Result := RegQueryStringValue(HKCU,
    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{B7E6C0A1-3F2E-4C9D-8A11-2F5C7D9E4B60}_is1',
    Name, Value);
end;

function InitializeSetup(): Boolean;
var
  PrevVersion, PrevUninstaller, Question: String;
  Attempt, ResultCode: Integer;
begin
  Result := True;

  { Nothing installed yet: an ordinary first install. }
  if not QueryUninstallValue('DisplayVersion', PrevVersion) then
    Exit;

  { The same version is already here - offer a reinstall over it. A silent Setup
    cannot answer the question, so it reinstalls without asking, exactly like the
    different-version path below. }
  if PrevVersion = '{#AppVersion}' then
  begin
    if not WizardSilent then
      if MsgBox('Marine Operability Analysis {#AppVersion} is already installed.' + NewLine +
                'Reinstall it over the existing copy?',
                mbConfirmation, MB_YESNO) = IDNO then
        Result := False;
    Exit;
  end;

  { A different version is installed. Propose to uninstall it first. A silent
    Setup cannot answer the question, so it takes the "yes" path. }
  if not WizardSilent then
  begin
    Question := 'Version ' + PrevVersion + ' of Marine Operability Analysis is installed.' +
                NewLine + NewLine +
                'This installer is version {#AppVersion}. Uninstall the older version' +
                NewLine + 'first, then install this one?';
    if MsgBox(Question, mbConfirmation, MB_YESNO) = IDNO then
    begin
      MsgBox('Setup cannot continue while version ' + PrevVersion + ' is installed.' + #13#10 +
             'Uninstall it from Settings > Apps, then run this installer again.',
             mbInformation, MB_OK);
      Result := False;
      Exit;
    end;
  end;

  if not QueryUninstallValue('UninstallString', PrevUninstaller) or (PrevUninstaller = '') then
  begin
    MsgBox('The installed version was found, but its uninstaller could not be located.' +
           NewLine +
           'Uninstall it from Settings > Apps, then run this installer again.',
           mbError, MB_OK);
    Result := False;
    Exit;
  end;

  if not Exec(RemoveQuotes(PrevUninstaller), '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART',
              '', SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
  begin
    MsgBox('The older version could not be uninstalled automatically (exit code ' +
           IntToStr(ResultCode) + ').' + NewLine +
           'Uninstall it from Settings > Apps, then run this installer again.',
           mbError, MB_OK);
    Result := False;
    Exit;
  end;

  { The uninstaller may relaunch itself from %TEMP%; wait until its uninstall
    key is gone (up to ~30 s) so files are not written while they are deleted. }
  for Attempt := 1 to 60 do
  begin
    if not QueryUninstallValue('DisplayVersion', PrevVersion) then
      Break;
    Sleep(500);
  end;
  if QueryUninstallValue('DisplayVersion', PrevVersion) then
  begin
    MsgBox('The older version is still being removed.' + NewLine +
           'Wait a moment and run this installer again.',
           mbError, MB_OK);
    Result := False;
  end;
end;
