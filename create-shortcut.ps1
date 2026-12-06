param([switch]$Packaged)
$ErrorActionPreference = 'Stop'
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut((Join-Path $desktop 'Shelfspace.lnk'))
if ($Packaged) {
    $link.TargetPath = Join-Path $PSScriptRoot 'dist/Shelfspace/Shelfspace.exe'
    if (!(Test-Path -LiteralPath $link.TargetPath)) { throw 'Build Shelfspace first.' }
    $link.IconLocation = "$($link.TargetPath),0"
} else {
    $link.TargetPath = Join-Path $env:SystemRoot 'System32/wscript.exe'
    $link.Arguments = '"' + (Join-Path $PSScriptRoot 'launch.vbs') + '"'
    $link.IconLocation = Join-Path $PSScriptRoot 'shelfspace/static/logo.ico'
}
$link.WorkingDirectory = $PSScriptRoot
$link.Description = 'Shelfspace — Your collection. Your universe.'
$link.Save()
