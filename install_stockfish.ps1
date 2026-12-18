# Downloads the official Stockfish 19 build for Windows and checks its checksum.
$ErrorActionPreference = "Stop"
$url  = "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/stockfish-windows-x86-64-universal.zip"
$hash = "3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7"
$dir  = Split-Path -Parent $MyInvocation.MyCommand.Path
$bin  = Join-Path $dir "bin"
$zip  = Join-Path $env:TEMP "stockfish-windows.zip"
$tmp  = Join-Path $env:TEMP "stockfish-windows"

New-Item -ItemType Directory -Force -Path $bin | Out-Null
Write-Host "Downloading Stockfish 19 (about 80 MB) from github.com/official-stockfish ..."
$ProgressPreference = "SilentlyContinue"
Invoke-WebRequest -Uri $url -OutFile $zip
if ((Get-FileHash $zip -Algorithm SHA256).Hash.ToLower() -ne $hash) {
    Remove-Item $zip -Force
    throw "The downloaded file does not match the expected checksum, so it was deleted."
}
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
Expand-Archive -Path $zip -DestinationPath $tmp
$exe = Get-ChildItem $tmp -Recurse -Filter "stockfish*.exe" | Select-Object -First 1
Copy-Item $exe.FullName (Join-Path $bin "stockfish.exe") -Force
Remove-Item $zip, $tmp -Recurse -Force
Write-Host "Stockfish installed."
