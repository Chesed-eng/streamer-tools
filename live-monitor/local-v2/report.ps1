# LiveMonitor 分析报告：读当天 CSV，找出卡顿点，给出根因判断
$ErrorActionPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$LogDir = Join-Path $Root 'logs'
$csv = Get-ChildItem $LogDir -Filter 'monitor-*.csv' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $csv) { Write-Host '还没有日志，先运行 start.bat 采集一段时间。' -ForegroundColor Yellow; Read-Host '按回车关闭'; exit }

$data = @(Import-Csv $csv.FullName | Where-Object { $_.Timestamp })
if ($data.Count -eq 0) { Write-Host '日志为空。' -ForegroundColor Yellow; Read-Host '按回车关闭'; exit }

function NumAvg($col) {
    $v = @($data | ForEach-Object { $x = $_.$col; if ($x -ne '' -and $x -ne $null) { [double]$x } })
    if ($v.Count -gt 0) { [math]::Round((($v | Measure-Object -Average).Average),1) } else { '-' }
}
function NumMax($col) {
    $v = @($data | ForEach-Object { $x = $_.$col; if ($x -ne '' -and $x -ne $null) { [double]$x } })
    if ($v.Count -gt 0) { [math]::Round((($v | Measure-Object -Maximum).Maximum),1) } else { '-' }
}

$total  = $data.Count
$stalls = @($data | Where-Object { $_.Stall -eq '1' })

Write-Host ''
Write-Host "===== LiveMonitor 报告 =====" -ForegroundColor Cyan
Write-Host "日志文件: $($csv.Name)"
Write-Host "采样条数: $total"
Write-Host "时间范围: $($data[0].Timestamp) ~ $($data[-1].Timestamp)"
Write-Host ''

Write-Host '--- 整体概况 ---' -ForegroundColor Green
Write-Host ("CPU     平均 {0}% / 峰值 {1}%" -f (NumAvg 'CPU%'), (NumMax 'CPU%'))
Write-Host ("内存    平均 {0}% / 峰值 {1}%   (已用约 {2}MB / 共 {3}MB)" -f (NumAvg 'MemUsedPct'), (NumMax 'MemUsedPct'), (NumAvg 'MemUsedMB'), $data[0].MemTotalMB)
Write-Host ("提交内存 平均 {0}% / 峰值 {1}%   (上限 {2}MB)" -f (NumAvg 'CommitPct'), (NumMax 'CommitPct'), $data[0].CommitLimitMB)
Write-Host ("显卡    平均 {0}% / 峰值 {1}%" -f (NumAvg 'GpuUtilPct'), (NumMax 'GpuUtilPct'))
Write-Host ("显存    平均 {0}% / 峰值 {1}%   (峰值 {2} / {3} MB)" -f (NumAvg 'GpuMemPct'), (NumMax 'GpuMemPct'), (NumMax 'GpuMemUsedMB'), $data[0].GpuMemTotalMB)
Write-Host ''

# 最吃资源的进程（按出现频率统计）
Write-Host '--- 常驻吃内存前几名 ---' -ForegroundColor Green
$memNames = @{}
foreach ($d in $data) {
    if ($d.TopMem) {
        foreach ($item in ($d.TopMem -split ';')) {
            if ($item -match '^(.+):(\d+)MB$') {
                $n = $matches[1]; $mb = [int]$matches[2]
                if (-not $memNames.ContainsKey($n) -or $memNames[$n] -lt $mb) { $memNames[$n] = $mb }
            }
        }
    }
}
$memNames.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 6 | ForEach-Object {
    Write-Host ("  {0,-24} {1} MB" -f $_.Key, $_.Value)
}
Write-Host ''

Write-Host '--- 最吃 CPU 前几名（出现频次）---' -ForegroundColor Green
$cpuCount = @{}
foreach ($d in $data) {
    if ($d.TopCPU) {
        foreach ($item in ($d.TopCPU -split ';')) {
            if ($item -match '^(.+):(\d+)%$') {
                $n = $matches[1]
                if ($cpuCount.ContainsKey($n)) { $cpuCount[$n]++ } else { $cpuCount[$n] = 1 }
            }
        }
    }
}
if ($cpuCount.Count -gt 0) {
    $cpuCount.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 6 | ForEach-Object {
        Write-Host ("  {0,-24} 上榜 {1} 次" -f $_.Key, $_.Value)
    }
} else { Write-Host '  （无）' }
Write-Host ''

if ($stalls.Count -gt 0) {
    Write-Host ("--- 检测到卡顿 {0} 次 ---" -f $stalls.Count) -ForegroundColor Red
    $stalls | Select-Object -First 25 | ForEach-Object {
        Write-Host ("  {0}  延迟{1}ms  原因:{2}" -f $_.Timestamp, $_.DelayMs, $_.StallReason) -ForegroundColor Yellow
        if ($_.PrevSample) { Write-Host ("     卡之前: {0}" -f $_.PrevSample) -ForegroundColor DarkYellow }
        Write-Host ("     卡之后: CPU={0}% 内存={1}% commit={2}% 显存={3}%" -f $_.'CPU%', $_.MemUsedPct, $_.CommitPct, $_.GpuMemPct) -ForegroundColor DarkGray
    }
    if ($stalls.Count -gt 25) { Write-Host ("  ... 共 {0} 条，完整数据看 Excel" -f $stalls.Count) }
    Write-Host ''
    Write-Host '--- 根因汇总 ---' -ForegroundColor Green
    $reasons = @{}
    foreach ($s in $stalls) {
        foreach ($r in ($s.StallReason -split ';' | Where-Object { $_ })) {
            if ($reasons.ContainsKey($r)) { $reasons[$r]++ } else { $reasons[$r] = 1 }
        }
    }
    $reasons.GetEnumerator() | Sort-Object Value -Descending | ForEach-Object {
        $explain = switch ($_.Key) {
            'HIGH_MEM'    { '内存使用 >90%，物理内存不够' }
            'COMMIT_HIGH' { '提交内存逼近上限，系统在硬盘上倒数据（典型响应慢）' }
            'VRAM_FULL'   { '显存 >92%，透明素材/图层太多' }
            'CPU_PEAK'    { 'CPU >90%，软解/软编压力' }
            'UNKNOWN'     { '各项均正常，可能是驱动/软件层瞬间卡顿' }
            default       { $_.Key }
        }
        Write-Host ("  [{0} 次] {1} — {2}" -f $_.Value, $_.Key, $explain) -ForegroundColor Yellow
    }
} else {
    Write-Host '--- 未检测到明显卡顿点 ---' -ForegroundColor Green
    Write-Host '采样期间机器响应正常。若你主观感觉卡但这里没记录，可能卡得很短（<1.3秒）。'
}

Write-Host ''
Write-Host '原始数据（可用 Excel 打开）:' -ForegroundColor DarkGray
Write-Host $csv.FullName
Write-Host ''
Read-Host '按回车关闭'
