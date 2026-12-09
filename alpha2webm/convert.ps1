param(
    [Parameter(Mandatory = $false)]
    [string]$Source
)

$ErrorActionPreference = 'Stop'

function Find-FF($exe) {
    $local = Join-Path $PSScriptRoot ('bin\' + $exe)
    if (Test-Path $local) { return $local }
    $c = Get-ChildItem 'D:\Tools\ffmpeg' -Recurse -Filter $exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($c) { return $c.FullName }
    return $null
}

$ffmpeg  = Find-FF 'ffmpeg.exe'
$ffprobe = Find-FF 'ffprobe.exe'
if (-not $ffmpeg -or -not $ffprobe) {
    Write-Host 'ERROR: ffmpeg/ffprobe not found under D:\Tools\ffmpeg'
    exit 1
}

if (-not $Source) {
    $Source = Read-Host 'Drag the material folder here, then press Enter'
}
$Source = $Source.Trim('"').Trim()
if (-not (Test-Path $Source -PathType Container)) {
    Write-Host "ERROR: folder not found: $Source"
    exit 1
}

$outDir = Join-Path $Source 'converted'
New-Item -ItemType Directory -Force $outDir | Out-Null
$log = Join-Path $outDir 'report.txt'
"name`tcodec`tpix_fmt`tres`tfps`talpha`tsize_MB" | Out-File $log -Encoding utf8

$exts = @('.mp4', '.mov', '.webm', '.avi', '.mkv', '.m4v')
$files = Get-ChildItem $Source -File | Where-Object { $exts -contains $_.Extension.ToLower() }
if (-not $files) {
    Write-Host 'No video files found in this folder.'
    exit 0
}

Write-Host ("Found " + $files.Count + " file(s). Output -> " + $outDir)
Write-Host ''

foreach ($f in $files) {
    $info = & $ffprobe -v error -select_streams v:0 -show_entries stream=codec_name,pix_fmt,width,height,r_frame_rate -of default=noprint_wrappers=1 $f.FullName
    $h = @{}
    foreach ($line in $info) {
        $kv = $line -split '=', 2
        if ($kv.Count -eq 2) { $h[$kv[0]] = $kv[1] }
    }
    $pix      = $h['pix_fmt']
    $hasAlpha = ($pix -match 'a')
    $res      = "$($h['width'])x$($h['height'])"
    $srcMB    = [math]::Round($f.Length / 1MB, 1)

    "{0}`t{1}`t{2}`t{3}`t{4}`t{5}`t{6}" -f $f.Name, $h['codec_name'], $pix, $res, $h['r_frame_rate'], $hasAlpha, $srcMB |
        Out-File $log -Append -Encoding utf8

    $outName = [System.IO.Path]::GetFileNameWithoutExtension($f.Name) + '.webm'
    $outFile = Join-Path $outDir $outName

    Write-Host ("[" + $pix + "] " + $f.Name + "  ->  " + $outName)

    if ($hasAlpha) {
        $pixOut = 'yuva420p'
    } else {
        $pixOut = 'yuv420p'
    }

    $ffArgs = @(
        '-y', '-v', 'error', '-stats',
        '-i', $f.FullName,
        '-vf', 'scale=-2:720:flags=lanczos,fps=30',
        '-c:v', 'libvpx-vp9',
        '-pix_fmt', $pixOut,
        '-b:v', '0', '-crf', '32',
        '-row-mt', '1', '-deadline', 'good', '-cpu-used', '4',
        '-an'
    )
    if ($hasAlpha) { $ffArgs += '-auto-alt-ref'; $ffArgs += '0' }
    $ffArgs += $outFile

    & $ffmpeg @ffArgs

    if ($LASTEXITCODE -eq 0 -and (Test-Path $outFile)) {
        $newMB = [math]::Round((Get-Item $outFile).Length / 1MB, 1)
        Write-Host ("  OK: " + $newMB + " MB (source " + $srcMB + " MB)")
    } else {
        Write-Host '  FAILED'
    }
    Write-Host ''
}

Write-Host ('Done. Output folder: ' + $outDir)
Write-Host ('Report: ' + $log)
