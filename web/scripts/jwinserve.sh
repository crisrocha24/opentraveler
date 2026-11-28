#!/usr/bin/env bash
# Serve the mock build from Windows-native node on jeranaias, so it is
# reachable at http://jeranaias:5180 (a WSL listener is only on Windows
# localhost under WSL2 NAT). Run after `jbuild.sh` has built ~/mfgr-web/dist.
# usage: web/scripts/jwinserve.sh
set -euo pipefail
ssh_j() { ssh -i ~/.ssh/id_ed25519_jeranaias -o BatchMode=yes Jesse@jeranaias "$@" 2>&1 | grep -v -i "post-quantum\|store now\|server may need"; }

# 1. WSL: stop the WSL preview (by its PID), copy dist + server to C:
wsl_script=$(cat <<'EOF'
old=$(ss -ltnp 'sport = :5180' | grep -o 'pid=[0-9]*' | cut -d= -f2 | head -1)
[ -n "$old" ] && kill "$old" 2>/dev/null && echo "stopped wsl preview $old" || true
rm -rf /mnt/c/Users/Jesse/mfgr-web/dist
mkdir -p /mnt/c/Users/Jesse/mfgr-web
cp -r ~/mfgr-web/dist /mnt/c/Users/Jesse/mfgr-web/dist
cp ~/mfgr-web/scripts/serve-dist.mjs /mnt/c/Users/Jesse/mfgr-web/serve-dist.mjs
echo COPIED
EOF
)
b64=$(printf %s "$wsl_script" | base64 -w0)
ssh_j "wsl -d Ubuntu-22.04 -- env B64=$b64 bash -lc 'eval \"\$(echo \$B64 | base64 -d)\"'"

# 2. Windows: stop whatever listens on 5180 (by PID), start node detached
ps_script=$(cat <<'EOF'
$ErrorActionPreference = 'SilentlyContinue'
Get-NetTCPConnection -LocalPort 5180 -State Listen | ForEach-Object {
  $p = Get-Process -Id $_.OwningProcess
  if ($p.ProcessName -eq 'node') { Stop-Process -Id $p.Id -Force; "stopped pid $($p.Id)" } else { "port 5180 held by $($p.ProcessName) pid $($p.Id); left alone" }
}
Start-Sleep -Milliseconds 500
$node = (Get-Command node).Source
$cmd = "`"$node`" C:\Users\Jesse\mfgr-web\serve-dist.mjs C:\Users\Jesse\mfgr-web\dist 5180 0.0.0.0"
$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd; CurrentDirectory = 'C:\Users\Jesse\mfgr-web' }
"WIN_PID $($r.ProcessId)"
Start-Sleep -Seconds 2
try { "WIN_HTTP " + (Invoke-WebRequest -UseBasicParsing http://127.0.0.1:5180/).StatusCode } catch { "WIN_HTTP failed" }
EOF
)
enc=$(printf %s "$ps_script" | iconv -f UTF-8 -t UTF-16LE | base64 -w0)
ssh_j "powershell -NoProfile -EncodedCommand $enc"
