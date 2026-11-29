# Prints every change in the live B01 sorting pipeline while you present items to the camera:
# controller mode, gate motion, the camera decision, and which motor the material routes to.
# Usage: .\Watch-Sorting.ps1            (runs 10 minutes; Ctrl+C stops it)
param([string]$Dashboard = 'http://127.0.0.1:8765', [int]$Seconds = 600)

$ErrorActionPreference = 'Stop'
$end = (Get-Date).AddSeconds($Seconds)
$last = ''
Write-Output "Watching $Dashboard/api/hardware for $Seconds s. Press Ctrl+C to stop."
while ((Get-Date) -lt $end) {
    try {
        $h = Invoke-RestMethod "$Dashboard/api/hardware" -TimeoutSec 4
        $s = $h.status
        $sort = $h.sort
        $online = if ($h.online) { 'online' } else { 'OFFLINE' }
        $line = "controller $online | mode $($s.mode) | gate $($s.gate) | $($sort.phase): $($sort.message)"
        if ($sort.material) {
            $target = if ($sort.destination) { $sort.destination } else { $sort.material }
            $motor = ''
            for ($i = 0; $i -lt @($s.settings.servos).Count; $i++) {
                $servo = $s.settings.servos[$i]
                if ($servo.material -eq $target) {
                    $motor = " -> Motor $($i + 1)"
                    if ($servo.enabled -eq $false) { $motor += ' (out of service)' }
                }
            }
            $line += " | $($sort.material)$motor"
            if ($sort.actuated) { $line += ' | GATE COMMANDED' }
        }
        if ($h.camera_error) { $line += " | camera: $($h.camera_error)" }
        if ($h.error) { $line += " | controller: $($h.error)" }
    } catch {
        $line = "Dashboard not reachable at $Dashboard. Start it with .\Start-CampusVision.ps1"
    }
    if ($line -ne $last) {
        Write-Output ((Get-Date -Format 'HH:mm:ss') + '  ' + $line)
        $last = $line
    }
    Start-Sleep -Milliseconds 700
}
