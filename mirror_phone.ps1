# Mirrors the Android phone's screen on the laptop with scrcpy so you can watch the scraper work.
# Install once:  winget install Genymobile.scrcpy
# The scraper itself only needs adb; mirroring is optional.

$scrcpy = Get-Command scrcpy -ErrorAction SilentlyContinue
if (-not $scrcpy) {
    $found = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Recurse -Filter scrcpy.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($found) { $scrcpy = $found.FullName } else { Write-Error "scrcpy not found. Install it: winget install Genymobile.scrcpy"; exit 1 }
} else { $scrcpy = $scrcpy.Source }

# --stay-awake keeps the phone on while plugged in; --no-audio avoids playing video sound on the laptop
& $scrcpy --stay-awake --no-audio --window-title "KUKU TV phone"
