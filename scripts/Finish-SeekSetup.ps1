#requires -Version 5.1
<#
.SYNOPSIS
    Registers the libusb device-interface GUID for the Seek Compact.

.DESCRIPTION
    Use this after Windows Device Manager has bound Microsoft's inbox WinUSB
    driver to the Seek Compact "iAP Interface" (interface 0).

    Binding WinUSB through Device Manager does not add the device-interface
    GUID that libusb looks for.  This helper adds that GUID under the camera's
    WinUSB device node, power-cycles the camera's USB port so WinUSB registers
    it and the device starts cleanly, then waits for the interface to return.
    It is safe to run more than once.  Windows stores the driver binding and
    the GUID per USB port, so run it once for each port you want to use.

    Run Finish-SeekSetup.bat (self-elevating), or call this script from an
    already elevated PowerShell.  The app's Camera error screen has a
    "Finish setup" button that starts the batch file.
#>
[CmdletBinding()]
param(
    [switch]$NoMessageBox
)

$ErrorActionPreference = 'Stop'
$script:ExitCode = 1
$script:Summary = ''
$logDir = Join-Path $env:ProgramData 'SeekThermalViewer'
$logPath = Join-Path $logDir 'driver-setup.log'
$deviceInterfaceGuid = '{B7A5C7A2-6E5E-4C7D-9F3D-5A1D3C8E2F10}'

function Write-SetupLog {
    param([Parameter(Mandatory)][string]$Message)
    $line = '{0}  {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    try {
        Add-Content -LiteralPath $logPath -Value $line -Encoding UTF8
    } catch {
    }
    Write-Host $line
}

function Show-ResultDialog {
    param([string]$Text, [bool]$IsError)
    if ($NoMessageBox) {
        return
    }
    try {
        $shell = New-Object -ComObject WScript.Shell
        $icon = if ($IsError) { 48 } else { 64 }
        [void]$shell.Popup($Text, 0, 'Seek Thermal Viewer setup', $icon)
    } catch {
    }
}

function Test-IsAdministrator {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not (Test-IsAdministrator)) {
    $arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    if ($NoMessageBox) {
        $arguments += ' -NoMessageBox'
    }
    try {
        Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $arguments | Out-Null
        exit 0
    } catch {
        Write-Host 'Administrator approval was cancelled. Nothing was changed.'
        exit 3
    }
}

New-Item -ItemType Directory -Path $logDir -Force | Out-Null
Write-SetupLog '================================================================'
Write-SetupLog ("Seek Thermal Viewer setup started by {0} on {1}" -f $env:USERNAME, $env:PROCESSOR_ARCHITECTURE)

try {
    $device = @(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
        Where-Object { $_.InstanceId -match '^USB\\VID_289D&PID_0010&MI_00\\' }) |
        Select-Object -First 1

    if ($null -eq $device) {
        Write-SetupLog 'No present USB\VID_289D&PID_0010&MI_00 interface was found.'
        $script:Summary = 'The Seek Compact iAP Interface was not found. Plug the camera directly into a USB-C data port and try again.'
        $script:ExitCode = 2
    } else {
        $instanceId = [string]$device.InstanceId
        $service = ''
        try {
            $service = [string](Get-PnpDeviceProperty -InstanceId $instanceId -KeyName 'DEVPKEY_Device_Service' -ErrorAction Stop).Data
        } catch {
        }
        if (-not $service) {
            try {
                $service = [string](Get-ItemProperty -LiteralPath "HKLM:\SYSTEM\CurrentControlSet\Enum\$instanceId" -Name Service -ErrorAction Stop).Service
            } catch {
            }
        }

        Write-SetupLog ("Found interface {0}" -f $instanceId)
        Write-SetupLog ("Status before: state='{0}', problem={1}, service='{2}'" -f $device.Status, $device.Problem, $service)

        if ($service -notmatch '^winusb$') {
            Write-SetupLog 'WinUSB is not assigned to iAP Interface yet.'
            $script:Summary = "Windows has not bound the WinUSB driver to 'iAP Interface' yet.`n`n" +
                "1. Open Device Manager and find iAP Interface (hardware ID USB\VID_289D&PID_0010&MI_00).`n" +
                "2. Update driver -> Browse my computer -> Let me pick from a list -> Universal Serial Bus devices -> WinUsb Device.`n" +
                "3. Run Finish-SeekSetup again.`n`n" +
                "The app's Driver guide walks through the same steps."
            $script:ExitCode = 3
        } else {
            $deviceParameters = "HKLM:\SYSTEM\CurrentControlSet\Enum\$instanceId\Device Parameters"
            if (-not (Test-Path -LiteralPath $deviceParameters)) {
                New-Item -Path $deviceParameters -Force | Out-Null
            }
            New-ItemProperty -LiteralPath $deviceParameters -Name 'DeviceInterfaceGUIDs' `
                -PropertyType MultiString -Value @($deviceInterfaceGuid) -Force | Out-Null
            Write-SetupLog ("DeviceInterfaceGUIDs set to {0}" -f $deviceInterfaceGuid)

            # WinUSB can keep a freshly bound IN pipe halted until the camera is
            # power-cycled.  Toggling the composite parent is the software
            # equivalent of unplugging and re-plugging the camera.  Persisted
            # driver bindings and the GUID above survive the re-enumeration.
            $parent = @(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
                Where-Object { $_.InstanceId -match '^USB\\VID_289D&PID_0010\\[0-9A-Fa-f&]+$' }) |
                Select-Object -First 1
            $powerCycled = $false
            if ($null -ne $parent) {
                try {
                    Write-SetupLog ("Power-cycling composite device {0}..." -f $parent.InstanceId)
                    Disable-PnpDevice -InstanceId $parent.InstanceId -Confirm:$false -ErrorAction Stop
                    Start-Sleep -Seconds 2
                    Enable-PnpDevice -InstanceId $parent.InstanceId -Confirm:$false -ErrorAction Stop
                    $powerCycled = $true
                } catch {
                    Write-SetupLog ("Power-cycle failed: {0}" -f $_.Exception.Message)
                }
            }
            if (-not $powerCycled) {
                try {
                    $output = & pnputil.exe /restart-device "$instanceId" 2>&1 | Out-String
                    Write-SetupLog ("pnputil /restart-device exit={0}: {1}" -f $LASTEXITCODE, $output.Trim())
                } catch {
                    Write-SetupLog ("pnputil /restart-device failed: {0}" -f $_.Exception.Message)
                }
            }

            $after = $null
            $waitUntil = (Get-Date).AddSeconds(15)
            while ((Get-Date) -lt $waitUntil) {
                $after = @(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
                    Where-Object { $_.InstanceId -match '^USB\\VID_289D&PID_0010&MI_00\\' }) |
                    Select-Object -First 1
                if ($null -ne $after -and $after.Status -eq 'OK') { break }
                Start-Sleep -Milliseconds 500
            }
            if ($null -ne $after) {
                Write-SetupLog ("Status after: state='{0}', problem={1}" -f $after.Status, $after.Problem)
                if ($after.Status -eq 'OK') {
                    $script:ExitCode = 0
                    $script:Summary = 'Camera interface registration is complete and the camera has been power-cycled. Return to Seek Thermal Viewer; it will reconnect automatically. If the viewer still reports that the camera stopped responding, unplug and re-plug the camera once.'
                } else {
                    $script:ExitCode = 4
                    $script:Summary = 'The GUID was written, but the camera interface is not healthy yet. Unplug and re-plug the camera, then start the viewer again.'
                }
            } else {
                $script:ExitCode = 4
                $script:Summary = 'The camera interface disappeared while it was being restarted. Unplug and re-plug the camera, then start the viewer again.'
            }
        }
    }
} catch {
    Write-SetupLog ("Unexpected error: {0}" -f $_.Exception.ToString())
    $script:Summary = 'Setup failed before it finished. See the setup log for details: ' + $logPath
    $script:ExitCode = 1
}

Write-SetupLog ("RESULT exit={0}: {1}" -f $script:ExitCode, $script:Summary)
Show-ResultDialog -Text ($script:Summary + "`n`nLog: " + $logPath) -IsError ($script:ExitCode -ne 0)
exit $script:ExitCode
