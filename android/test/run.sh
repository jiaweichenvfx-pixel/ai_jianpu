#!/bin/bash
# Use only with a disposable, already-running emulator.
set -euo pipefail
cd "$(dirname "$0")/../.."
[[ "${ANDROID_SERIAL:-}" =~ ^emulator-[0-9]+$ ]] || { echo '请通过 ANDROID_SERIAL 指定专用测试模拟器。'; exit 1; }
sdk="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
export PATH="${JAVA_HOME:?请设置 JAVA_HOME}/bin:$sdk/platform-tools:$PATH"
bt="${BUILD_TOOLS:-$sdk/build-tools/35.0.0}"
platform="${ANDROID_JAR:-$sdk/platforms/android-35/android.jar}"
w="$(mktemp -d)"
SHIPU_TEST_CODE="$w/code" .venv/bin/python android/test/loopback.py &
pid=$!
trap 'kill -TERM "$pid" || true; rm -rf "$w"' EXIT
cd android
javac --release 11 -cp "$platform" -d "$w" test/Smoke.java
"$bt/aapt2" link -I "$platform" --manifest test/AndroidManifest.xml -o "$w/app.apk"
java -cp "$bt/lib/d8.jar" com.android.tools.r8.D8 --lib "$platform" --min-api 26 --output "$w" "$w"/cn/shipu/test/*.class
(cd "$w" && zip -q app.apk classes.dex)
"$bt/zipalign" -f -p 4 "$w/app.apk" "$w/aligned.apk"
"$bt/apksigner" sign --ks .local/shipu.jks --ks-pass file:.local/password --out "$w/smoke.apk" "$w/aligned.apk"
kill -0 "$pid"
adb -s "$ANDROID_SERIAL" install -r ../output/拾谱-Android.apk
adb -s "$ANDROID_SERIAL" install -r "$w/smoke.apk"
if [[ "${REMOTE_TEST:-}" == offline ]]; then
    adb -s "$ANDROID_SERIAL" shell am instrument -w -e offline 1 cn.shipu.test/.Smoke | tee "$w/result"
elif [[ "${REMOTE_TEST:-}" == 1 ]]; then
    adb -s "$ANDROID_SERIAL" shell am instrument -w -e invite "$(cat "$w/code")" cn.shipu.test/.Smoke | tee "$w/result"
else
    adb -s "$ANDROID_SERIAL" shell am instrument -w cn.shipu.test/.Smoke | tee "$w/result"
fi
grep -q 'PASS Android' "$w/result"
