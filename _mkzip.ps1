Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

$root = 'C:\Users\xvaibey\dev\rya'
$zipPath = 'C:\Users\xvaibey\Downloads\_orchid_real\source_new.zip'
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }

# Only what Dockerfile.project needs: pyproject, README, src/, deploy/, the project, buildspec
$includeDirs = @('src', 'deploy', 'examples\loan-renewal')
$includeFiles = @('pyproject.toml', 'README.md', 'buildspec.yml')
$excludePat = '\\(\.git|\.venv|__pycache__|\.rya|node_modules|\.pytest_cache|\.mypy_cache)(\\|$)'

$fs = [System.IO.File]::Open($zipPath, [System.IO.FileMode]::Create)
$zip = New-Object System.IO.Compression.ZipArchive($fs, [System.IO.Compression.ZipArchiveMode]::Create)

function Add-File($full, $entryName) {
  $entryName = $entryName -replace '\\', '/'
  $e = $zip.CreateEntry($entryName, [System.IO.Compression.CompressionLevel]::Optimal)
  $es = $e.Open()
  $bytes = [System.IO.File]::ReadAllBytes($full)
  $es.Write($bytes, 0, $bytes.Length)
  $es.Close()
}

$count = 0
foreach ($f in $includeFiles) {
  $full = Join-Path $root $f
  if (Test-Path $full) { Add-File $full $f; $count++ }
}
foreach ($d in $includeDirs) {
  $base = Join-Path $root $d
  if (-not (Test-Path $base)) { continue }
  Get-ChildItem $base -Recurse -File | ForEach-Object {
    if ($_.FullName -match $excludePat) { return }
    $rel = $_.FullName.Substring($root.Length + 1)
    Add-File $_.FullName $rel
    $count++
  }
}

$zip.Dispose()
$fs.Close()
Write-Output ("entries added: " + $count)
Write-Output ("zip size MB: " + [math]::Round((Get-Item $zipPath).Length/1MB, 2))
