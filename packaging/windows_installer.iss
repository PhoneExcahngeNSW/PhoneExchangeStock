; Windows 설치 파일 (Inno Setup 6). packaging/build.py 가 버전·경로를 넘겨서 실행한다.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\PartsReorder"
#endif
#ifndef OutDir
  #define OutDir "..\release"
#endif

[Setup]
AppId={{6F2B8D4E-3A1C-4B7E-9D2F-5A7C3E1B9D40}
AppName=수리·악세사리 자동주문
AppVersion={#AppVersion}
AppVerName=수리·악세사리 자동주문 {#AppVersion}
AppPublisher=Phone Exchange
DefaultDirName={localappdata}\Programs\PartsReorder
DefaultGroupName=수리·악세사리 자동주문
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutDir}
OutputBaseFilename=PartsReorder-{#AppVersion}-windows-setup
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\PartsReorder.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 바로가기 만들기"; Flags: checkedonce

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\수리·악세사리 자동주문"; Filename: "{app}\PartsReorder.exe"
Name: "{autodesktop}\수리·악세사리 자동주문"; Filename: "{app}\PartsReorder.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PartsReorder.exe"; Description: "지금 실행"; Flags: nowait postinstall skipifsilent
