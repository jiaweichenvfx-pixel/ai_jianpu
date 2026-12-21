#!/bin/bash
# Build from installed Android SDK 35 tools with SHA-256 pinned Maven dependencies.
set -euo pipefail
cd "$(dirname "$0")"
export JAVA_HOME="${JAVA_HOME:-$(/usr/libexec/java_home 2>/dev/null || echo /Applications/PyCharm.app/Contents/jbr/Contents/Home)}"
export PATH="$JAVA_HOME/bin:$PATH"
sdk="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
bt="${BUILD_TOOLS:-$sdk/build-tools/35.0.0}"
platform="${ANDROID_JAR:-$sdk/platforms/android-35/android.jar}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/classes" "$tmp/test"
lib=.local/deps
mkdir -p "$lib" "$tmp/assets"
while read -r digest artifact; do
    file="$lib/${artifact##*/}"
    if [[ ! -f "$file" ]]; then
        base=https://repo.maven.apache.org/maven2
        if [[ "$artifact" == com/android/tools/* ]]; then base=https://dl.google.com/dl/android/maven2; fi
        curl -fsSL --retry 2 "$base/$artifact" -o "$tmp/artifact"
        echo "$digest  $tmp/artifact" | shasum -a 256 -c -
        mv "$tmp/artifact" "$file"
    fi
    echo "$digest  $file" | shasum -a 256 -c - >/dev/null
done < maven.lock
unzip -oq "$lib"/iroh-android-*.aar -d "$tmp/iroh"
unzip -oq "$lib"/jna-*.aar -d "$tmp/jna"
mv "$tmp/iroh/jni" "$tmp/lib"
for abi in arm64-v8a armeabi-v7a x86 x86_64; do
    cp "$tmp/jna/jni/$abi/libjnidispatch.so" "$tmp/lib/$abi/"
done
deps=("$tmp/iroh/classes.jar" "$tmp/jna/classes.jar" "$lib"/iroh-*.jar "$lib"/kotlin-stdlib-*.jar "$lib"/kotlinx-coroutines-*.jar "$lib"/annotations-*.jar "$lib"/core-*.jar)
cp=$(IFS=:; echo "${deps[*]}")
java -cp "$lib/*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect -jvm-target 11 -classpath "$cp:$platform" -d "$tmp/classes" src/cn/shipu/player/*.kt
javac --release 11 -encoding UTF-8 -cp "$platform:$cp:$tmp/classes" -d "$tmp/classes" src/cn/shipu/player/*.java
cp ../static/{*.mjs,index.html,icons.svg,logo.svg,style.css,LUCIDE-LICENSE} "$tmp/assets/"
javac --release 11 -encoding UTF-8 -cp "$tmp/classes" -d "$tmp/test" AddressTest.java
java -ea -cp "$tmp/classes:$tmp/test" cn.shipu.player.AddressTest
"$bt/aapt2" compile --dir res -o "$tmp/res.zip"
"$bt/aapt2" link -I "$platform" -A "$tmp/assets" --manifest AndroidManifest.xml -o "$tmp/app.apk" "$tmp/res.zip"
java -cp "$lib"/r8-*.jar com.android.tools.r8.D8 --lib "$platform" --min-api 26 --output "$tmp" "$tmp/classes/cn/shipu/player/"*.class "${deps[@]}"
(cd "$tmp" && zip -qr app.apk classes*.dex lib)
"$bt/zipalign" -p 4 "$tmp/app.apk" "$tmp/aligned.apk"
mkdir -p ../output
(
    umask 077
    mkdir -p .local
    if [[ ! -f .local/shipu.jks ]]; then
        openssl rand -hex 32 > .local/password
        keytool -genkeypair -keystore .local/shipu.jks -alias shipu -keyalg RSA -keysize 3072 \
          -dname 'CN=Shipu Local Android' -validity 10000 -storepass:file .local/password
    fi
)
"$bt/apksigner" sign --ks .local/shipu.jks --ks-pass file:.local/password --out "$tmp/shipu.apk" "$tmp/aligned.apk"
"$bt/apksigner" verify --verbose "$tmp/shipu.apk"
cp "$tmp/shipu.apk" ../output/拾谱-Android.apk
"$bt/aapt2" dump badging ../output/拾谱-Android.apk | head -16 || true
