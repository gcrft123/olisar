# Keeps the Olisar bots in this account's home folder running, on a Windows PC that's their
# server. A scheduled task starts it when Windows starts up (see olisar/runtime/native.py), and
# the app replaces it here, in .olisar-server, whenever it changes. One runs per account, for
# all of its bots.
#
# A bot is a folder called olisar or olisar-<id> with a server.json, and it's meant to be on
# unless there's a file called off in it. Written for Windows PowerShell 5.1, in ASCII: without
# a byte order mark it reads a file in the system's own code page.
$ErrorActionPreference = 'Stop'
$base = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Add-Type -Namespace Olisar -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint flags);'
$clock = [Diagnostics.Stopwatch]::StartNew()
$bots = @{}  # folder -> its latest process, and when that was started

function Start-Bot($dir) {
  $tag = (Get-Content -Raw -LiteralPath "$dir\server.json" | ConvertFrom-Json).tag
  $exe = "$dir\app\$tag\backend\olisar-backend.exe"
  if (-not $tag -or -not [IO.File]::Exists($exe)) { return }
  $null = [IO.Directory]::CreateDirectory("$dir\logs")
  foreach ($name in 'console', 'console-error') {  # why the last run ended
    try { [IO.File]::Copy("$dir\logs\$name.log", "$dir\logs\$name-before.log", $true) } catch { }
  }
  # Two files, because Start-Process won't send both to one.
  $process = Start-Process -FilePath $exe -ArgumentList "--server-run `"$dir`"" -WorkingDirectory $base `
    -WindowStyle Hidden -RedirectStandardOutput "$dir\logs\console.log" `
    -RedirectStandardError "$dir\logs\console-error.log" -PassThru
  $before = $bots[$dir]
  $bots[$dir] = @{ process = $process; began = $clock.Elapsed.TotalSeconds }
  # Start-Process kept no handle to it, and without one HasExited asks Windows about the process
  # id, which another process may have been given by the time the bot has exited. Reading Handle
  # opens one and keeps it, and Windows doesn't give the id out again while it's open.
  $null = $process.Handle
  if ($before) { $before.process.Dispose() }
}

while ($true) {
  $any = $false
  foreach ($dir in [IO.Directory]::GetDirectories($base, 'olisar*')) {
    if ((Split-Path -Leaf $dir) -notmatch '^olisar(-|$)') { continue }
    if (-not [IO.File]::Exists("$dir\server.json") -or [IO.File]::Exists("$dir\off")) { continue }
    $any = $true
    $bot = $bots[$dir]
    if ($bot -and -not $bot.process.HasExited) { continue }
    if ($bot -and $clock.Elapsed.TotalSeconds - $bot.began -lt 10) { continue }
    try { Start-Bot $dir } catch { }  # a file being replaced, say; the next turn tries again
  }
  # ES_CONTINUOUS, with ES_SYSTEM_REQUIRED while a bot is on. The display can still sleep.
  $flags = if ($any) { [uint32]2147483649 } else { [uint32]2147483648 }
  $null = [Olisar.Power]::SetThreadExecutionState($flags)
  Start-Sleep -Seconds 2
}
