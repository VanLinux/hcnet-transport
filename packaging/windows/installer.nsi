; SPDX-License-Identifier: GPL-3.0-only
Target amd64-unicode
Unicode true
RequestExecutionLevel user
SetCompressor /SOLID lzma

!include "MUI2.nsh"
!include "LogicLib.nsh"

!define APP "HCNet Transport"
!define EXE "HCNet Transport.exe"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\VanLinux.HCNetTransport"

Name "${APP} ${VERSION}"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\${APP}"
InstallDirRegKey HKCU "${UNINSTALL_KEY}" "InstallLocation"
BrandingText "VanLinux"

!define MUI_ICON "${PAYLOAD}/HCNet.ico"
!define MUI_UNICON "${PAYLOAD}/HCNet.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${BANNER}"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "Abrir HCNet Transport"

!define MUI_WELCOMEPAGE_TITLE "Instalar ${APP} ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "Este asistente instalará HCNet Transport y el motor de microsimulación SUMO en tu cuenta de Windows.$\r$\n$\r$\nPulsa Siguiente para continuar."
!insertmacro MUI_PAGE_WELCOME
!define MUI_PAGE_CUSTOMFUNCTION_PRE DirectoryPre
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Spanish"

VIProductVersion "${FILE_VERSION}"
VIAddVersionKey /LANG=1034 "ProductName" "${APP}"
VIAddVersionKey /LANG=1034 "CompanyName" "VanLinux"
VIAddVersionKey /LANG=1034 "FileDescription" "Instalador de HCNet Transport con SUMO"
VIAddVersionKey /LANG=1034 "LegalCopyright" "Héctor Alonso Benítez García"
VIAddVersionKey /LANG=1034 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1034 "FileVersion" "${FILE_VERSION}"

Var ExistingDir
Var Mutex

Function .onInit
    SetRegView 64
    System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\VanLinux.HCNetTransport.Setup") p .r0 ?e'
    Pop $1
    StrCpy $Mutex $0
    ${If} $0 == 0
    ${OrIf} $1 == 183
        SetErrorLevel 1
        MessageBox MB_OK|MB_ICONEXCLAMATION "Ya hay un instalador de HCNet abierto." /SD IDOK
        Abort
    ${EndIf}
    ReadRegStr $ExistingDir HKCU "${UNINSTALL_KEY}" "InstallLocation"
    ${If} $ExistingDir != ""
        StrCpy $INSTDIR $ExistingDir
    ${EndIf}
FunctionEnd

Function DirectoryPre
    ${If} $ExistingDir != ""
        Abort
    ${EndIf}
FunctionEnd

Section "HCNet Transport"
    SetShellVarContext current
    InitPluginsDir
    SetOutPath "$PLUGINSDIR\payload"
    File /r "${PAYLOAD}/*"
    WriteUninstaller "$PLUGINSDIR\payload\Desinstalar.exe"
    retry:
    ClearErrors
    ExecWait '"$PLUGINSDIR\payload\runtime\python.exe" -B "$PLUGINSDIR\payload\Fuentes del instalador\update_install.py" "$INSTDIR" "$PLUGINSDIR\payload" "$PLUGINSDIR\error.txt"' $0
    ${If} ${Errors}
        StrCpy $0 1
    ${EndIf}
    ${If} $0 != 0
        StrCpy $1 "No se pudo instalar HCNet. Se conservaron los archivos personales."
        IfFileExists "$PLUGINSDIR\error.txt" 0 show_error
        FileOpen $2 "$PLUGINSDIR\error.txt" r
        FileReadUTF16LE $2 $1
        FileClose $2
        show_error:
        ${If} $0 == 2
            MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$1" /SD IDCANCEL IDRETRY retry
        ${Else}
            MessageBox MB_OK|MB_ICONSTOP "$1" /SD IDOK
        ${EndIf}
        SetErrorLevel $0
        Quit
    ${EndIf}

    SetOutPath "$DOCUMENTS"
    CreateShortCut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\${EXE}" "" "$INSTDIR\HCNet.ico" 0
    CreateShortCut "$DESKTOP\${APP}.lnk" "$INSTDIR\${EXE}" "" "$INSTDIR\HCNet.ico" 0

    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${APP}"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "VanLinux"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "URLInfoAbout" "https://github.com/VanLinux/hcnet-transport"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\${EXE}"
    WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '$\"$INSTDIR\Desinstalar.exe$\"'
    WriteRegDWORD HKCU "${UNINSTALL_KEY}" "EstimatedSize" ${SIZE_KIB}
    WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
    WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
    SetRegView 64
    SetShellVarContext current
    Delete "$SMPROGRAMS\${APP}.lnk"
    Delete "$DESKTOP\${APP}.lnk"
    DeleteRegKey HKCU "${UNINSTALL_KEY}"
    !include "${UNINSTALL_FILES}"
    RMDir "$INSTDIR"
SectionEnd
