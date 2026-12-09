#ifndef VERSION
  #error VERSION is required
#endif
#ifndef PAYLOAD
  #error PAYLOAD is required
#endif
#ifndef OUTPUT
  #error OUTPUT is required
#endif

[Setup]
AppId={{BAE3F8C0-61D7-46E4-94B0-02B3A81C1D2D}
AppName=Artian Weapon Suite
AppVersion={#VERSION}
DefaultDirName={localappdata}\Programs\Artian-Weapon-Suite
DefaultGroupName=Artian Weapon Suite
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
CloseApplications=no
RestartApplications=no
OutputDir={#OUTPUT}
OutputBaseFilename=Artian-Weapon-Suite-{#VERSION}-windows-x64-setup
Compression=lzma2
SolidCompression=yes
DisableProgramGroupPage=yes
UninstallDisplayName=Artian Weapon Suite

[Files]
Source: "{#PAYLOAD}\*"; DestDir: "{app}\versions\{#VERSION}"; Flags: recursesubdirs createallsubdirs uninsneveruninstall
; Retain the entire existing launcher, or install the entire new one.
Source: "{#PAYLOAD}\maintenance\*"; DestDir: "{app}\launcher"; Flags: recursesubdirs createallsubdirs uninsneveruninstall; Check: ShouldInstallLauncher

[Icons]
Name: "{group}\Artian Weapon Suite"; Filename: "{app}\launcher\Artian-Maintenance.exe"; Parameters: "launch --root ""{app}"""

[Code]
var
  InstallLauncher: Boolean;

function ShouldInstallLauncher: Boolean;
begin
  Result := InstallLauncher;
end;

function TreeContainedIn(Left, Right: String): Boolean;
var
  FindRec: TFindRec;
  Source, Target: String;
begin
  Result := True;
  if not FindFirst(Left + '\*', FindRec) then
    exit;
  try
    repeat
      if (FindRec.Name <> '.') and (FindRec.Name <> '..') then begin
        Source := Left + '\' + FindRec.Name;
        Target := Right + '\' + FindRec.Name;
        { Do not follow junctions or other reparse points during validation. }
        if (FindRec.Attributes and $400) <> 0 then begin
          Result := False;
          exit;
        end;
        if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then begin
          if not DirExists(Target) or not TreeContainedIn(Source, Target) then begin
            Result := False;
            exit;
          end;
        end else if not FileExists(Target) or
          (GetSHA256OfFile(Source) <> GetSHA256OfFile(Target)) then begin
          Result := False;
          exit;
        end;
      end;
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

function IsCompleteLauncher(Root: String): Boolean;
var
  FindRec: TFindRec;
  Launcher, Reference: String;
begin
  Result := False;
  Launcher := Root + '\launcher';
  if not FileExists(Launcher + '\Artian-Maintenance.exe') or
    not DirExists(Launcher + '\_internal') then
    exit;
  if not FindFirst(Root + '\versions\*', FindRec) then
    exit;
  try
    repeat
      if (FindRec.Name <> '.') and (FindRec.Name <> '..') and
        ((FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) and
        ((FindRec.Attributes and $400) = 0) then begin
        Reference := Root + '\versions\' + FindRec.Name + '\maintenance';
        if FileExists(Reference + '\Artian-Maintenance.exe') and
          DirExists(Reference + '\_internal') then begin
          try
            if TreeContainedIn(Launcher, Reference) and
              TreeContainedIn(Reference, Launcher) then begin
              Result := True;
              exit;
            end;
          except
            { Unreadable launcher files cannot be safely retained. }
          end;
        end;
      end;
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

function IsUpdate: Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/ARTIANUPDATE=1') = 0 then
      Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Root: String;
  FindRec: TFindRec;
begin
  Result := '';
  Root := ExpandConstant('{app}');
  InstallLauncher := False;
  if IsUpdate and not FileExists(Root + '\.artian-install') then begin
    Result := 'An update requires an existing Artian installation.';
    exit;
  end;
  if DirExists(Root) and not FileExists(Root + '\.artian-install') then begin
    if FindFirst(Root + '\*', FindRec) then begin
      try
        repeat
          if (FindRec.Name <> '.') and (FindRec.Name <> '..') then begin
            Result := 'The installation directory is not empty and is not an Artian installation.';
            exit;
          end;
        until not FindNext(FindRec);
      finally
        FindClose(FindRec);
      end;
    end;
  end;
  if DirExists(Root + '\versions\{#VERSION}') then
    Result := 'This version already exists. Existing version payloads are never overwritten.';
  if Result <> '' then
    exit;
  if DirExists(Root + '\launcher') then begin
    if not IsCompleteLauncher(Root) then
      Result := 'The existing launcher is incomplete or does not match an installed version. Close the app and helpers, then move the launcher directory aside before installing a different version.';
  end else if FileExists(Root + '\launcher') then
    Result := 'The launcher path is not a directory. Close the app and helpers, then move it aside before installing a different version.'
  else
    InstallLauncher := True;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Root: String;
  ResultCode: Integer;
begin
  if CurStep = ssPostInstall then begin
    Root := ExpandConstant('{app}');
    if not SaveStringToFile(Root + '\.artian-install', 'Artian Weapon Suite'#13#10, False) then
      RaiseException('Could not create installation marker.');
    if not IsUpdate then begin
      if not Exec(Root + '\launcher\Artian-Maintenance.exe',
        'activate --root "' + Root + '" --version "{#VERSION}"',
        Root, SW_HIDE, ewWaitUntilTerminated, ResultCode) then
        RaiseException('Could not start activation.');
      if ResultCode <> 0 then
        RaiseException(Format('Activation failed (exit code %d).', [ResultCode]));
    end;
  end;
end;
