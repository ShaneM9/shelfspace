Option Explicit
Dim shell, fs, root, python, launcher
Set shell = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
root = fs.GetParentFolderName(WScript.ScriptFullName)
python = fs.BuildPath(root, ".venv\Scripts\pythonw.exe")
launcher = fs.BuildPath(root, "launcher.py")
If Not fs.FileExists(python) Then
    MsgBox "Run setup.ps1 to install Shelfspace first.", vbExclamation, "Shelfspace"
    WScript.Quit 1
End If
shell.CurrentDirectory = root
shell.Run Chr(34) & python & Chr(34) & " " & Chr(34) & launcher & Chr(34), 0, False
