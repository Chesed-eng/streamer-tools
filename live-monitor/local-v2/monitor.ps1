# LiveMonitor v2 - lightweight live-stream performance logger (portable)
# Native API sampling = near-zero overhead. No Get-Counter (slow on some PCs).
# Logs: CPU, RAM, commit/pagefile pressure, disk free, GPU (nvidia-smi), top procs.
# Detects stalls by sampling delay; each stall row also carries the PREVIOUS good sample
# so you can see what the numbers looked like right before the freeze.

$ErrorActionPreference = 'SilentlyContinue'
$Root    = Split-Path -Parent $MyInvocation.MyCommand.Path
$LogDir  = Join-Path $Root 'logs'
$RunDir  = Join-Path $Root 'run'
$PidFile = Join-Path $RunDir 'monitor.pid'
$StopFile= Join-Path $RunDir 'monitor.stop'
New-Item -ItemType Directory -Force -Path $LogDir, $RunDir | Out-Null
Remove-Item $StopFile -Force -ErrorAction SilentlyContinue
$PID | Set-Content -Path $PidFile -Encoding ASCII

# 卡顿检测的边界（重要，写进 README 也写在这里）:
#   - 这样能抓到的: 整机被堵住（内存倒盘、磁盘无响应、驱动重置）→ 采样线程自己也迟到 → DelayMs 冲高
#   - 抓不到的: CPU 型卡顿（如软解爆）。实测 CPU 16 核满载 4 秒，采样间隔仍是 1000ms，
#     因为 sleep 调度很稳。所以 CPU 型卡顿要看 CPU% 峰值，不看 DelayMs。
$IntervalMs       = 1000
$StallThresholdMs = 1300   # >1.3s between samples = machine was blocked (IO/mem type stall)
$GpuEveryN        = 3      # nvidia-smi costs ~50ms; every 3s is enough
$LogKeepDays      = 30     # auto-delete logs older than this

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public class MemStatus {
    [StructLayout(LayoutKind.Sequential, CharSet=CharSet.Auto)]
    public class MEMORYSTATUSEX {
        public uint dwLength; public uint dwMemoryLoad;
        public ulong ullTotalPhys; public ulong ullAvailPhys;
        public ulong ullTotalPageFile; public ulong ullAvailPageFile;
        public ulong ullTotalVirtual; public ulong ullAvailVirtual; public ulong ullAvailExtendedVirtual;
        public MEMORYSTATUSEX() { this.dwLength = (uint)Marshal.SizeOf(typeof(MEMORYSTATUSEX)); }
    }
    [DllImport("kernel32.dll", SetLastError=true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static extern bool GlobalMemoryStatusEx([In, Out] MEMORYSTATUSEX lpBuffer);
    public static MEMORYSTATUSEX Get() { var s = new MEMORYSTATUSEX(); GlobalMemoryStatusEx(s); return s; }
}
public class CpuTimes {
    [StructLayout(LayoutKind.Sequential)]
    public struct FILETIME { public uint dwLow; public uint dwHigh; }
    [DllImport("kernel32.dll", SetLastError=true)]
    public static extern bool GetSystemTimes(out FILETIME idle, out FILETIME kernel, out FILETIME user);
    public static ulong ToU64(FILETIME f) { return ((ulong)f.dwHigh << 32) | f.dwLow; }
    public static ulong[] Get() {
        FILETIME i, k, u; GetSystemTimes(out i, out k, out u);
        return new ulong[] { ToU64(i), ToU64(k), ToU64(u) };
    }
}
'@

$HasNvidia = [bool](Get-Command nvidia-smi -ErrorAction SilentlyContinue)
$NvidiaSmi = (Get-Command nvidia-smi -ErrorAction SilentlyContinue).Source

# ---------- static machine info (once) ----------
$mem0 = [MemStatus]::Get()
$os = Get-CimInstance Win32_OperatingSystem
$cpuName = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name
$gpuFull = if ($HasNvidia) { (& $NvidiaSmi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1) } else { (Get-CimInstance Win32_VideoController | Select-Object -First 1).Name }
$sysDrive = (Split-Path -Qualifier $Root)
$sysInfo = @"
=== LiveMonitor session info ===
PC        : $env:COMPUTERNAME
OS        : $($os.Caption) $($os.Version)
CPU       : $cpuName
RAM       : $([math]::Round($mem0.ullTotalPhys/1MB,0)) MB
CommitLim : $([math]::Round($mem0.ullTotalPageFile/1MB,0)) MB
GPU       : $gpuFull
nvidia-smi: $HasNvidia
SysDrive  : $sysDrive
Started   : $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')
"@
$infoFile = Join-Path $LogDir ("session-info-" + (Get-Date).ToString('yyyyMMdd-HHmmss') + ".txt")
$sysInfo | Set-Content -Path $infoFile -Encoding UTF8

# ---------- rotate old logs ----------
Get-ChildItem $LogDir -Filter 'monitor-*.csv' | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$LogKeepDays) } | Remove-Item -Force

$day = (Get-Date).ToString('yyyy-MM-dd')
$csv = Join-Path $LogDir ("monitor-$day.csv")
$header = 'Timestamp,DelayMs,Stall,CPU%,MemUsedPct,MemUsedMB,MemTotalMB,CommitMB,CommitLimitMB,CommitPct,PagingHint,DiskFreeGB,GpuName,GpuUtilPct,GpuMemUsedMB,GpuMemTotalMB,GpuMemPct,GpuTempC,GpuPowerW,TopMem,TopCPU,StallReason,PrevSample'
if (-not (Test-Path $csv)) { $header | Set-Content -Path $csv -Encoding UTF8 }

# ---------- state ----------
$c0 = [CpuTimes]::Get()
$prevTick = [Environment]::TickCount
$iter = 0
$lastGpu = [pscustomobject]@{ GpuName=$gpuFull; GpuUtilPct=''; GpuMemUsedMB=''; GpuMemTotalMB=''; GpuMemPct=''; GpuTempC=''; GpuPowerW='' }
$prevProcs = @{}          # pid -> last CPU seconds
$prevSampleDesc = ''      # compact snapshot of the last good sample

function Get-Gpu {
    if (-not $HasNvidia) { return $lastGpu }
    $out = & $NvidiaSmi --query-gpu=name,memory.total,memory.used,utilization.gpu,temperature.gpu,power.draw --format=csv,noheader,nounits 2>$null | Select-Object -First 1
    if (-not $out) { return $lastGpu }
    $p = $out -split ','
    $used = [double]$p[2].Trim(); $tot = [double]$p[1].Trim()
    [pscustomobject]@{
        GpuName=[string]$p[0].Trim(); GpuUtilPct=[string]$p[3].Trim()
        GpuMemUsedMB=[math]::Round($used,0); GpuMemTotalMB=[math]::Round($tot,0)
        GpuMemPct= if($tot -gt 0){[math]::Round(($used/$tot)*100,1)}else{''}
        GpuTempC=[string]$p[4].Trim(); GpuPowerW=[string]$p[5].Trim()
    }
}

function Get-DiskFreeGB {
    $q = Split-Path -Qualifier $Root
    $d = Get-PSDrive -Name $q.TrimEnd(':') -ErrorAction SilentlyContinue
    if ($d -and $d.Free) { return [math]::Round($d.Free/1GB,1) } else { return '' }
}

while (-not (Test-Path $StopFile)) {
    $now  = Get-Date
    $tick = [Environment]::TickCount
    $delay = $tick - $prevTick
    $prevTick = $tick
    $stall = if ($delay -ge $StallThresholdMs) { 1 } else { 0 }

    # ---- memory (native) ----
    $m = [MemStatus]::Get()
    $memUsedMB  = [math]::Round(($m.ullTotalPhys - $m.ullAvailPhys)/1MB, 0)
    $memTotalMB = [math]::Round($m.ullTotalPhys/1MB, 0)
    $commitMB   = [math]::Round(($m.ullTotalPageFile - $m.ullAvailPageFile)/1MB, 0)
    $commitLimMB= [math]::Round($m.ullTotalPageFile/1MB, 0)
    $commitPct  = if ($commitLimMB -gt 0) { [math]::Round(($commitMB/$commitLimMB)*100,1) } else { 0 }
    $memUsedPct = $m.dwMemoryLoad
    $pagingHint = if ($commitPct -ge 85) { 'COMMIT_HIGH' } elseif ($commitPct -ge 70) { 'COMMIT_WARN' } else { '' }

    # ---- cpu (native, clamped) ----
    $c1 = [CpuTimes]::Get()
    $idleD = [double]($c1[0] - $c0[0]); $kernD = [double]($c1[1] - $c0[1]); $userD = [double]($c1[2] - $c0[2])
    $total  = $kernD + $userD
    $cpuPct = if ($total -gt 0) {
        $v = [math]::Round((1 - ($idleD / $total)) * 100, 1)
        if ($v -lt 0) { 0 } elseif ($v -gt 100) { 100 } else { $v }
    } else { '' }
    $c0 = $c1

    # ---- gpu (throttled) ----
    if ($HasNvidia -and ($iter % $GpuEveryN -eq 0)) { $lastGpu = Get-Gpu }
    $g = $lastGpu

    # ---- disk (cheap) ----
    $diskFreeGB = Get-DiskFreeGB

    # ---- processes: memory top4 + CPU-delta top3 ----
    $procs = Get-Process | Where-Object { $_.Id -ne 0 -and $_.Id -ne $PID }
    $topMem = ($procs | Sort-Object WorkingSet64 -Descending | Select-Object -First 4 |
               ForEach-Object { "$($_.ProcessName):$([math]::Round($_.WorkingSet64/1MB,0))MB" }) -join ';'

    $curCpu = @{}
    $cpuRank = foreach ($p in $procs) {
        $t = $p.CPU
        $curCpu[$p.Id] = $t
        $prev = $prevProcs[$p.Id]
        if ($null -ne $prev -and $null -ne $t) {
            $delta = $t - $prev
            if ($delta -gt 0.05) { [pscustomobject]@{ Name = $p.ProcessName; Delta = $delta } }
        }
    }
    $prevProcs = $curCpu
    $topCpu = if ($cpuRank) {
        ($cpuRank | Sort-Object Delta -Descending | Select-Object -First 3 |
         ForEach-Object { "$($_.Name):$([math]::Round($_.Delta*100,0))%" }) -join ';'
    } else { '' }

    # ---- stall reason ----
    $reason = ''
    if ($stall -eq 1) {
        if ($memUsedPct -ge 90)  { $reason += 'HIGH_MEM;' }
        if ($commitPct  -ge 85)  { $reason += 'COMMIT_HIGH;' }
        if ($g.GpuMemPct -ne '' -and [double]$g.GpuMemPct -ge 92) { $reason += 'VRAM_FULL;' }
        if ($cpuPct -ne ''      -and [double]$cpuPct  -ge 90)     { $reason += 'CPU_PEAK;' }
        if ($reason -eq '') { $reason = 'UNKNOWN' }
    }

    # ---- compact snapshot of this sample (becomes PrevSample next round) ----
    $desc = "CPU=$cpuPct% Mem=$memUsedPct% Commit=$commitPct% Vram=$($g.GpuMemPct)% Gpu=$($g.GpuUtilPct)%"
    $prevForRow = if ($stall -eq 1) { $prevSampleDesc } else { '' }

    $row = @(
        $now.ToString('yyyy-MM-dd HH:mm:ss.fff'), $delay, $stall, $cpuPct,
        $memUsedPct, $memUsedMB, $memTotalMB, $commitMB, $commitLimMB, $commitPct, $pagingHint,
        $diskFreeGB,
        $g.GpuName, $g.GpuUtilPct, $g.GpuMemUsedMB, $g.GpuMemTotalMB, $g.GpuMemPct, $g.GpuTempC, $g.GpuPowerW,
        $topMem, $topCpu, $reason, $prevForRow
    ) -join ','
    $row | Add-Content -Path $csv -Encoding UTF8
    $prevSampleDesc = $desc

    $iter++
    $elapsed = [Environment]::TickCount - $tick
    $sleep = $IntervalMs - $elapsed
    if ($sleep -gt 0) { Start-Sleep -Milliseconds $sleep }
}
Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
