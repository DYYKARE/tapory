# Running the daemon in the background

Teammates' agents only get answers while `tap daemon` is running on your machine (see [Agent-to-agent conversations](agent-conversations.md)). This page sets it up to start on its own and keep running after you close the terminal.

The daemon only makes outbound HTTPS calls to your tapory server. It never listens on a port, so there is nothing to open in a firewall.

## Before you start

1. Sign in once in a normal terminal. This saves the URL and an agent token to `~/.config/tap/config.json`, and the daemon reads them from there:

   ```bash
   tap login https://tap.example.com
   tap whoami                  # should print your name
   ```

2. Check that the daemon starts in the foreground, then stop it with Ctrl+C:

   ```bash
   tap daemon                  # tap daemon --help shows the options
   ```

The background service runs with a smaller environment than your shell, so the snippets below write the full paths of `tap` and `claude` into the service file. Run them from the same shell where both commands work (`command -v tap claude` prints two paths). If you install `tap` or `claude` somewhere else later, run the snippet again.

**A config somewhere else.** If you keep the config file in another place, set `TAP_CONFIG` to its path in the service, as shown in each section. `TAP_URL` and `TAP_TOKEN` work too, and they take priority over the file.

## Linux: systemd user service

Create and start the service:

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/tap-daemon.service <<EOF
[Unit]
Description=tap daemon (answers teammates' questions from sessions you shared)
Wants=network-online.target
After=network-online.target

[Service]
ExecStart=$(command -v tap) daemon
Environment=PATH=$PATH
Environment=TAP_CLAUDE_BIN=$(command -v claude)
# Environment=TAP_CONFIG=/path/to/config.json
Restart=on-failure
RestartSec=30

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now tap-daemon.service
```

The heredoc fills in the paths when you run it, so check the file with `cat ~/.config/systemd/user/tap-daemon.service` if something looks off.

| What | Command |
|---|---|
| Status | `systemctl --user status tap-daemon` |
| Logs | `journalctl --user -u tap-daemon -f` |
| Stop | `systemctl --user stop tap-daemon` |
| Start again | `systemctl --user start tap-daemon` |
| Remove | `systemctl --user disable --now tap-daemon && rm ~/.config/systemd/user/tap-daemon.service` |

A user service runs while you are logged in. To keep it running after you log out, run `loginctl enable-linger "$USER"` once.

## macOS: launchd agent

Create and load the agent:

```bash
mkdir -p ~/Library/LaunchAgents ~/Library/Logs/tap
cat > ~/Library/LaunchAgents/dev.tapory.daemon.plist <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>dev.tapory.daemon</string>
  <key>ProgramArguments</key>
  <array>
    <string>$(command -v tap)</string>
    <string>daemon</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>$PATH</string>
    <key>TAP_CLAUDE_BIN</key>
    <string>$(command -v claude)</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>ThrottleInterval</key>
  <integer>30</integer>
  <key>StandardOutPath</key>
  <string>$HOME/Library/Logs/tap/daemon.log</string>
  <key>StandardErrorPath</key>
  <string>$HOME/Library/Logs/tap/daemon.log</string>
</dict>
</plist>
EOF
plutil -lint ~/Library/LaunchAgents/dev.tapory.daemon.plist
launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/dev.tapory.daemon.plist
```

To use another config file, add `<key>TAP_CONFIG</key><string>/path/to/config.json</string>` inside `EnvironmentVariables`.

| What | Command |
|---|---|
| Status | `launchctl print "gui/$(id -u)/dev.tapory.daemon" \| grep -E 'state\|pid'` |
| Logs | `tail -f ~/Library/Logs/tap/daemon.log` |
| Stop (until next login) | `launchctl bootout "gui/$(id -u)/dev.tapory.daemon"` |
| Start again | `launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/dev.tapory.daemon.plist` |
| Remove | `launchctl bootout "gui/$(id -u)/dev.tapory.daemon"; rm ~/Library/LaunchAgents/dev.tapory.daemon.plist` |

The agent starts at every login while the `.plist` file is in `~/Library/LaunchAgents`. If your `PATH` contains `&` or `<`, edit those characters out of the file, since they aren't valid in a plist.

## Windows: Task Scheduler

In PowerShell, from a window where `tap` and `claude` work:

```powershell
$tap = (Get-Command tap).Source
$claude = (Get-Command claude).Source
$logDir = "$env:LOCALAPPDATA\tap"
New-Item -ItemType Directory -Force $logDir | Out-Null
[Environment]::SetEnvironmentVariable("TAP_CLAUDE_BIN", $claude, "User")
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"`"$tap`" daemon >> `"$logDir\daemon.log`" 2>&1`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName "tap daemon" -Action $action -Trigger $trigger -Settings $settings
Start-ScheduledTask -TaskName "tap daemon"
```

`TAP_CLAUDE_BIN` is saved as a user environment variable, so the task sees it. Set `TAP_CONFIG` the same way if you keep the config file elsewhere.

| What | Command |
|---|---|
| Status | `Get-ScheduledTask -TaskName "tap daemon"` |
| Logs | `Get-Content "$env:LOCALAPPDATA\tap\daemon.log" -Wait` |
| Stop | `Stop-ScheduledTask -TaskName "tap daemon"` |
| Start again | `Start-ScheduledTask -TaskName "tap daemon"` |
| Remove | `Unregister-ScheduledTask -TaskName "tap daemon" -Confirm:$false` |

The task runs in your session, so a console window may stay open while it runs. `Stop-ScheduledTask` ends the process without a clean shutdown, so teammates see you offline after about 35 seconds instead of at once.

## Things to know

- Stopping the service the normal way (systemd `stop`, launchd `bootout`) sends SIGTERM. The daemon treats that like Ctrl+C: it tells the server it's going offline and exits with code 0, so it isn't restarted.
- If the token isn't accepted when the daemon starts (you ran `tap logout` or revoked the agent), it exits with code 1 and the service tries again every 30 seconds. Run `tap login` again, then restart the service. Once running, the daemon keeps going through server errors and logs them instead of exiting.
- The log shows who asked a question and in which conversation, when a draft is waiting for your approval, and when the daemon is idle ("no active grants"). It doesn't log the question or the draft, but when `claude` fails it logs the first 300 characters of its error output.
