#!/bin/zsh
set -eu
cd "${0:A:h:h}"
bundle="$PWD/拾谱.app"
test -x "$bundle/Contents/MacOS/ShiPu" || { echo '缺少拾谱启动程序'; exit 1; }
plutil -lint "$bundle/Contents/Info.plist"
codesign --verify --strict "$bundle"
test -s "$bundle/Contents/Resources/AppIcon.icns"
"$bundle/Contents/MacOS/ShiPu" --test &
pid=$!
trap 'kill -TERM $pid 2>/dev/null || true' EXIT
for i in {1..120}; do
  if curl -fs http://127.0.0.1:18685/api/health | grep -q '"app":"shipu"'; then
    curl -fs http://127.0.0.1:18685/ | grep -q '拾谱'
    wait $pid
    trap - EXIT
    echo 'Launcher and local page OK'
    exit 0
  fi
  sleep .25
done
exit 1
