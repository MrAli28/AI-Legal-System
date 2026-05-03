# Use uppercase variable names to avoid clashing with reserved/read-only vars
$PORT = 5510
$WORKDIR = 'D:\New folder'
Write-Host "Ensuring port $PORT is free..."
$lines = netstat -ano | findstr ":$PORT"
if ($lines) {
    $pids = @()
    foreach ($l in $lines) {
        if ($l -match '\s+(\d+)$') { $pids += [int]$Matches[1] }
    }
    $pids = $pids | Sort-Object -Unique
    foreach ($killPid in $pids) {
        Write-Host "Killing PID $killPid"
        try { Stop-Process -Id $killPid -Force -ErrorAction SilentlyContinue } catch {}
    }
} else {
    Write-Host "No process found on port $PORT"
}

# Build a safe command string that sets the working directory and runs the venv python
# Use explicit quoting so paths with spaces are handled correctly.
$serverCmd = "& { Set-Location -LiteralPath `"$WORKDIR`"; & `".\\.venv\\Scripts\\python.exe`" server.py }"
Write-Host "Starting server in new PowerShell window..."
Start-Process -FilePath "powershell.exe" -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-Command", $serverCmd -WorkingDirectory $WORKDIR
Start-Sleep -Seconds 2
Write-Host "Opening browser to http://127.0.0.1:$PORT/"
Start-Process "http://127.0.0.1:$PORT/"
