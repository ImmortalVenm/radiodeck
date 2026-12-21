; RadioDeck Windows installer (NSIS 3).
; Build on Linux or Windows:  makensis -DVERSION=1.1.0 packaging/windows/radiodeck.nsi
; Installs per-user (no admin rights needed) to %LOCALAPPDATA%\Programs\RadioDeck,
; then runs install\install_windows.ps1 -ToolsOnly to download the decoders.
; Needs the PyInstaller build in dist\RadioDeck first (see packaging/radiodeck.spec).

Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"

!ifndef VERSION
  !define VERSION "0.0.0"
!endif
!define APPNAME "RadioDeck"
!define ROOT "..\.."
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\RadioDeck"

Name "${APPNAME} ${VERSION}"
OutFile "${ROOT}\dist\RadioDeck-${VERSION}-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\RadioDeck"
InstallDirRegKey HKCU "Software\RadioDeck" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "${APPNAME} ${VERSION}"

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "${APPNAME} installer"
VIAddVersionKey "LegalCopyright" "MIT License - James Trotter"

!define MUI_ICON "${ROOT}\packaging\icons\radiodeck.ico"
!define MUI_UNICON "${ROOT}\packaging\icons\radiodeck.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "This will install ${APPNAME} ${VERSION}, an SDR signal monitor.$\r$\n$\r$\nDuring setup a window will open to download the decoder programs (rtl-sdr, rtl_433 and others) from GitHub. An internet connection is required. Your settings and sensor history from earlier versions are kept.$\r$\n$\r$\nYour RTL-SDR must use the WinUSB driver (set with Zadig). If SDR#, SDR++ or SDR Console already work with it, you are set."
!define MUI_FINISHPAGE_RUN "$INSTDIR\RadioDeck.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Start ${APPNAME} now"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${ROOT}\LICENSE"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "RadioDeck" SecMain
  SectionIn RO
  ; Close a running copy first so its files can be replaced
  nsExec::Exec 'taskkill /IM RadioDeck.exe /F'

  ; Remove the old Python-script version (1.3.0 and earlier). Settings (data\) and decoders (bin\) are kept.
  RMDir /r "$INSTDIR\.venv"
  RMDir /r "$INSTDIR\radiodeck"
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\run.py"
  Delete "$INSTDIR\start.bat"
  Delete "$INSTDIR\requirements.txt"
  Delete "$INSTDIR\install\install_windows.bat"

  ; The standalone program built by PyInstaller (RadioDeck.exe + _internal\)
  SetOutPath "$INSTDIR"
  File /r "${ROOT}\dist\RadioDeck\*.*"
  File "${ROOT}\README.md"
  File "${ROOT}\LICENSE"
  File "${ROOT}\VERSION"
  SetOutPath "$INSTDIR\install"
  File "${ROOT}\install\install_windows.ps1"
  SetOutPath "$INSTDIR\packaging\icons"
  File "${ROOT}\packaging\icons\radiodeck.ico"
  File "${ROOT}\packaging\icons\radiodeck.png"
  SetOutPath "$INSTDIR"

  WriteUninstaller "$INSTDIR\Uninstall.exe"

  ; Shortcuts
  Delete "$SMPROGRAMS\${APPNAME}\*.lnk"
  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$INSTDIR\RadioDeck.exe"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME} (demo mode).lnk" "$INSTDIR\RadioDeck.exe" "--demo"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\Repair or update decoders.lnk" "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" '-NoProfile -ExecutionPolicy Bypass -NoExit -File "$INSTDIR\install\install_windows.ps1" -ToolsOnly' "$INSTDIR\packaging\icons\radiodeck.ico"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\Uninstall ${APPNAME}.lnk" "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\RadioDeck.exe"

  ; Add/Remove Programs entry (per-user)
  WriteRegStr HKCU "Software\RadioDeck" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST_KEY}" "Publisher" "James Trotter"
  WriteRegStr HKCU "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\RadioDeck.exe"
  WriteRegStr HKCU "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINST_KEY}" "URLInfoAbout" "https://github.com/ImmortalVenm/radiodeck"
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST_KEY}" "NoRepair" 1

  ; Download the decoder programs (visible window so progress and errors can be seen)
  DetailPrint "Downloading decoder programs (a PowerShell window will open)..."
  ExecWait '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\install\install_windows.ps1" -ToolsOnly' $0
  ${If} $0 != 0
    MessageBox MB_ICONEXCLAMATION|MB_OK "Downloading the decoder programs reported a problem (code $0).$\r$\n$\r$\nRadioDeck is installed. Run 'Repair or update decoders' from the Start menu later."
  ${EndIf}
SectionEnd

Section "Uninstall"
  nsExec::Exec 'taskkill /IM RadioDeck.exe /F'
  Delete "$DESKTOP\${APPNAME}.lnk"
  RMDir /r "$SMPROGRAMS\${APPNAME}"
  ; Remove only what RadioDeck created (safe even if installed into a shared folder).
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\radiodeck"
  RMDir /r "$INSTDIR\.venv"
  RMDir /r "$INSTDIR\bin"
  RMDir /r "$INSTDIR\data"
  RMDir /r "$INSTDIR\install"
  RMDir /r "$INSTDIR\packaging"
  Delete "$INSTDIR\RadioDeck.exe"
  Delete "$INSTDIR\run.py"
  Delete "$INSTDIR\start.bat"
  Delete "$INSTDIR\requirements.txt"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\VERSION"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINST_KEY}"
  DeleteRegKey HKCU "Software\RadioDeck"
SectionEnd
