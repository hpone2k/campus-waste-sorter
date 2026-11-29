# Moves the ESP32-CAM and the ESP32-S3 controller onto an existing Wi-Fi network (phone hotspot or router),
# verifies the camera, re-pairs the controller with the local dashboard and stops the old laptop hotspot.
# Connect the laptop to the same network first. The password is asked for here and never stored by this script.
# Usage: .\Set-StationWiFi.ps1 -Ssid 'Ask me who?'
param(
    [Parameter(Mandatory)][string]$Ssid,
    [ValidatePattern('^COM[1-9][0-9]{0,2}$')][string]$CameraPort = 'COM5',
    [ValidatePattern('^COM[1-9][0-9]{0,2}$')][string]$ControllerPort = 'COM10',
    [ValidateRange(1, 65535)][int]$DashboardPort = 8765,
    [switch]$KeepLaptopHotspot
)

$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSEdition -ne 'Desktop') {
    $arguments = @('-NoProfile', '-File', $PSCommandPath, '-Ssid', $Ssid, '-CameraPort', $CameraPort,
                   '-ControllerPort', $ControllerPort, '-DashboardPort', $DashboardPort)
    if ($KeepLaptopHotspot) { $arguments += '-KeepLaptopHotspot' }
    & "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" @arguments
    if ($LASTEXITCODE) { throw 'Wi-Fi change did not complete.' }
    return
}
if ($Ssid.Length -lt 1 -or $Ssid.Length -gt 32 -or $Ssid -match "[`t`r`n]") { throw 'Use an SSID of 1-32 characters.' }

# Shared serial and dashboard helpers. Dot-sourcing skips the pairing script's own main block.
. (Join-Path $PSScriptRoot 'Pair-BinController.ps1') -Port $ControllerPort -DashboardPort $DashboardPort

function Test-SameNetwork([string]$Ip) {
    $target = [Net.IPAddress]::Parse($Ip).GetAddressBytes()
    foreach ($local in Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue) {
        if ($local.PrefixLength -lt 8 -or $local.PrefixLength -gt 30) { continue }
        $mine = [Net.IPAddress]::Parse($local.IPAddress).GetAddressBytes()
        $bits = $local.PrefixLength
        $same = $true
        for ($i = 0; $i -lt 4 -and $bits -gt 0; $i++) {
            $mask = if ($bits -ge 8) { 255 } else { (0xFF -shl (8 - $bits)) -band 0xFF }
            if (($mine[$i] -band $mask) -ne ($target[$i] -band $mask)) { $same = $false }
            $bits -= 8
        }
        if ($same) { return $true }
    }
    return $false
}

function Save-CameraUrl([string]$Ip) {
    $snapshot = "http://$Ip/capture"
    $request = [Net.HttpWebRequest]::Create($snapshot)
    $request.Proxy = $null
    $request.Timeout = $request.ReadWriteTimeout = 8000
    $response = $request.GetResponse()
    try {
        if ($response.ContentType -notlike 'image/jpeg*' -or $response.ContentLength -lt 4) { throw 'The camera did not return a JPEG.' }
    } finally { $response.Dispose() }
    $runtime = Join-Path $PSScriptRoot 'vision/.runtime'
    [IO.Directory]::CreateDirectory($runtime) | Out-Null
    $target = Join-Path $runtime 'wifi-camera.json'
    $temp = "$target.tmp"
    [IO.File]::WriteAllText($temp, (@{ url = $snapshot } | ConvertTo-Json -Compress))
    if ([IO.File]::Exists($target)) { [IO.File]::Replace($temp, $target, [NullString]::Value) } else { [IO.File]::Move($temp, $target) }
    Write-Output "Camera verified and saved for the dashboard: $snapshot"
}

function Move-Camera([string]$Password) {
    if ([IO.Ports.SerialPort]::GetPortNames() -notcontains $CameraPort) {
        throw "Camera USB base not found on $CameraPort. Plug it in or pass -CameraPort."
    }
    $serial = New-Object IO.Ports.SerialPort($CameraPort, 460800, [IO.Ports.Parity]::None, 8, [IO.Ports.StopBits]::One)
    $serial.DtrEnable = $serial.RtsEnable = $false
    $serial.ReadTimeout = 600
    $serial.WriteTimeout = 1200
    $serial.NewLine = "`n"
    try {
        $serial.Open()
        $serial.DiscardInBuffer()
        $ready = $false
        $until = [DateTime]::UtcNow.AddSeconds(8)
        while (!$ready -and [DateTime]::UtcNow -lt $until) {
            $serial.Write("`nPING`n")
            try { $ready = $serial.ReadLine().Trim() -eq 'CW1 READY' } catch [TimeoutException] {}
        }
        if (!$ready) { throw "$CameraPort did not answer as the campus camera. Close any serial monitor on it and retry." }
        $old = ''
        $serial.Write("NET`n")
        try { if ($serial.ReadLine().Trim() -match '^CW1 NET \S+ ([0-9.]+)$') { $old = $Matches[1] } } catch [TimeoutException] {}
        Write-Host "Camera: was at $old. Sending the new network..."
        $serial.Write("JOIN`t$Ssid`t$Password`n")
        $address = $null
        $rebooted = $false
        $clock = [Diagnostics.Stopwatch]::StartNew()
        while (!$address -and $clock.Elapsed.TotalSeconds -lt 90) {
            Start-Sleep -Milliseconds 800
            $serial.Write("NET`n")
            try { $reply = $serial.ReadLine().Trim() } catch [TimeoutException] { $reply = '' }
            # Only an address on the laptop's own network counts; the old link can linger after JOIN.
            if ($reply -match '^CW1 NET \S+ ([0-9.]+)$' -and $Matches[1] -ne '0.0.0.0' -and $Matches[1] -ne $old -and
                (Test-SameNetwork $Matches[1])) {
                $address = $Matches[1]
            } elseif ($reply -like 'ERR*') { throw "Camera rejected the Wi-Fi settings: $reply" }
            if (!$address -and !$rebooted -and $clock.Elapsed.TotalSeconds -gt 25) {
                # The settings are already in flash. A clean boot joins reliably when a live switch stalls.
                Write-Host 'Camera: restarting it once to join the new network...'
                $serial.RtsEnable = $true; Start-Sleep -Milliseconds 200; $serial.RtsEnable = $false
                $rebooted = $true
                Start-Sleep -Seconds 4
                $serial.DiscardInBuffer()
            }
        }
        if (!$address) { throw "The camera did not join '$Ssid' within 90 seconds. Check the password and that the network is 2.4 GHz." }
        Write-Host "Camera joined '$Ssid' at $address."
        return $address
    } finally { $serial.Dispose() }
}

function Move-Controller([string]$Password) {
    if ([IO.Ports.SerialPort]::GetPortNames() -notcontains $ControllerPort) { throw "Controller not found on $ControllerPort." }
    $serial = [IO.Ports.SerialPort]::new($ControllerPort, 115200, [IO.Ports.Parity]::None, 8, [IO.Ports.StopBits]::One)
    $serial.DtrEnable = $serial.RtsEnable = $false
    $serial.ReadTimeout = 250
    $serial.WriteTimeout = 2000
    $serial.NewLine = "`n"
    $serial.Encoding = [Text.UTF8Encoding]::new($false)
    try {
        $serial.Open()
        $serial.DiscardInBuffer()
        $identity = {param($r) $r.device -ceq 'campus-bin-s3' -and ![string]::IsNullOrWhiteSpace($r.boot)}
        $info = $null
        $clock = [Diagnostics.Stopwatch]::StartNew()
        while (!$info -and $clock.Elapsed.TotalSeconds -lt 8) { $info = Get-BinSerialReply $serial 'INFO' $identity 800 }
        if (!$info) { throw "$ControllerPort did not identify as campus-bin-s3. Close Arduino Serial Monitor and retry." }
        Write-Host "Controller: was at $($info.ip). Sending the new network..."
        $command = 'WIFI ' + (@{ ssid = $Ssid; password = $Password } | ConvertTo-Json -Compress)
        try {
            $ack = Get-BinSerialReply $serial $command {param($r) $r.ok -eq $true -and $r.connecting -eq $true}
        } finally { $command = $null }
        if (!$ack) { throw 'The controller did not acknowledge the Wi-Fi settings.' }
        $address = $null
        $clock = [Diagnostics.Stopwatch]::StartNew()
        while (!$address -and $clock.Elapsed.TotalSeconds -lt 90) {
            Start-Sleep -Milliseconds 700
            $state = Get-BinSerialReply $serial 'INFO' $identity 1200
            if ($state -and $state.boot -cne $info.boot) { throw 'The controller restarted while joining Wi-Fi. Run this script again.' }
            if ($state -and $state.ip -ne $info.ip) { $address = Get-BinAddress $state }
        }
        if (!$address) { throw "The controller did not join '$Ssid' within 90 seconds." }
        Write-Host "Controller joined '$Ssid' at $address."
        $pair = Get-BinSerialReply $serial 'PAIR' $identity
        if (!$pair -or (Get-BinAddress $pair) -ne $address -or [string]$pair.key -cnotmatch '^[0-9a-fA-F]{32}$') {
            throw 'The controller supplied incomplete pairing information.'
        }
        $ack = Invoke-BinDashboard $DashboardPort '/api/hardware/pair' @{ address = $address; token = $pair.key }
        $pair = $null
        if ($ack.ok -ne $true) { throw 'The dashboard did not accept the controller at its new address.' }
        Write-Host "Dashboard re-paired with the controller at $address."
    } finally { $serial.Dispose() }
}

function Stop-LaptopHotspot {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $network = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]
    $tethering = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
    $resultType = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]
    $connection = $network::GetInternetConnectionProfile()
    if (!$connection) { return }
    $manager = $tethering::CreateFromConnectionProfile($connection)
    if ($manager.TetheringOperationalState -ne 'On') { Write-Output 'Laptop hotspot already off.'; return }
    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    $result = $asTask.MakeGenericMethod($resultType).Invoke($null, @($manager.StopTetheringAsync())).GetAwaiter().GetResult()
    Write-Output "Laptop hotspot stop: $($result.Status)"
}

try { $health = Invoke-BinDashboard $DashboardPort '/api/health' $null } catch { throw 'Start the dashboard first (.\Start-CampusVision.ps1).' }
if ($health.service -cne 'campus-waste-vision') { throw "Port $DashboardPort is not the campus dashboard." }

function Read-WifiPassword {
    # A small always-on-top Windows dialog, so the password is easy to enter outside the terminal.
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $form = New-Object Windows.Forms.Form
    $form.Text = 'Station Wi-Fi'
    $form.TopMost = $true
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $form.MinimizeBox = $false
    $form.ClientSize = New-Object Drawing.Size(380, 150)
    $label = New-Object Windows.Forms.Label
    $label.Text = "Password for Wi-Fi network '$Ssid':"
    $label.SetBounds(14, 14, 350, 20)
    $box = New-Object Windows.Forms.TextBox
    $box.UseSystemPasswordChar = $true
    $box.SetBounds(14, 40, 350, 24)
    $show = New-Object Windows.Forms.CheckBox
    $show.Text = 'Show password'
    $show.SetBounds(14, 72, 200, 22)
    $show.Add_CheckedChanged({ $box.UseSystemPasswordChar = !$show.Checked })
    $ok = New-Object Windows.Forms.Button
    $ok.Text = 'Connect devices'
    $ok.DialogResult = 'OK'
    $ok.SetBounds(150, 108, 120, 30)
    $cancel = New-Object Windows.Forms.Button
    $cancel.Text = 'Cancel'
    $cancel.DialogResult = 'Cancel'
    $cancel.SetBounds(278, 108, 86, 30)
    $form.Controls.AddRange(@($label, $box, $show, $ok, $cancel))
    $form.AcceptButton = $ok
    $form.CancelButton = $cancel
    $form.Add_Shown({ $form.Activate(); $box.Focus() })
    try {
        if ($form.ShowDialog() -ne 'OK') { throw 'Cancelled. No device was changed.' }
        $secure = New-Object Security.SecureString
        foreach ($c in $box.Text.ToCharArray()) { $secure.AppendChar($c) }
        $box.Text = ''
        return $secure
    } finally { $form.Dispose() }
}

Write-Output "A password window has opened on your screen. Enter the '$Ssid' password there."
$secure = Read-WifiPassword
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    if ($plain.Length -lt 8 -or $plain.Length -gt 63 -or $plain -match "[`t`r`n]") { throw 'Wi-Fi passwords are 8-63 characters.' }
    $cameraIp = Move-Camera $plain
    Move-Controller $plain
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    $plain = $null
    $secure.Dispose()
}
if (!(Test-SameNetwork $cameraIp)) { Write-Warning "The laptop is not on the camera's network ($cameraIp). Connect the laptop to '$Ssid'." }
Save-CameraUrl $cameraIp
if (!$KeepLaptopHotspot) { Stop-LaptopHotspot }
Write-Output "Done. Camera: http://${cameraIp}/capture  Stream: http://${cameraIp}:81/stream"
