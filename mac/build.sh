#!/bin/zsh
set -eu
cd "${0:A:h:h}"
app="$PWD/拾谱.app/Contents"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$app/MacOS" "$app/Resources" "$tmp/AppIcon.iconset"
cp mac/Info.plist "$app/Info.plist"
swiftc -swift-version 6 -O mac/main.swift -o "$app/MacOS/ShiPu"
for size in 16 32 128 256 512; do
    for ratio in 1 2; do
        px=$((size*ratio))
        base="icon_${size}x${size}"
        if [ "$ratio" = 2 ]; then base="${base}@2x"; fi
        sed "s|viewBox=\"0 0 40 40\"|width=\"$px\" height=\"$px\" viewBox=\"-4 -4 48 48\"|" static/logo.svg > "$tmp/source.svg"
        sips -s format png "$tmp/source.svg" --out "$tmp/AppIcon.iconset/$base.png" >/dev/null
    done
done
iconutil -c icns "$tmp/AppIcon.iconset" -o "$app/Resources/AppIcon.icns"
codesign --force --sign - "$app/.."
