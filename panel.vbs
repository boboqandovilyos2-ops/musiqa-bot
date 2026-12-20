Option Explicit
' MUSICBOT boshqaruv panelini konsol oynasisiz ochadi.

Dim fso, shell, base, script, pyw
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

base = fso.GetParentFolderName(WScript.ScriptFullName)
script = fso.BuildPath(base, "control_panel.py")
pyw = fso.BuildPath(base, ".venv\Scripts\pythonw.exe")

shell.CurrentDirectory = base
On Error Resume Next
If fso.FileExists(pyw) Then
    shell.Run """" & pyw & """ """ & script & """", 1, False
Else
    shell.Run "pythonw.exe """ & script & """", 1, False
End If
If Err.Number <> 0 Then
    MsgBox "Musicbot boshqaruv panelini ochib bo'lmadi." & vbCrLf & _
           "Avval setup.bat ni ishga tushiring." & vbCrLf & Err.Description, _
           vbExclamation, "Musicbot"
End If
