#!/usr/bin/env bash
# 构建宅家KTV 安卓版 APK（纯 javac + d8 + aapt2 + zipalign + apksigner，无 Gradle）
# 用法：bash maidong-src/android/build_apk.sh
set -e
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SRC_DIR/../.." && pwd)"
TOOLS="$ROOT/.tools"
JDK="$TOOLS/jdk-17.0.21.1+2/bin"
BT="$TOOLS/android-14"
PLAT="$TOOLS/android-34/android.jar"
OUT="$SRC_DIR/build"
DIST="$ROOT/maidong-src/dist"
VER_NAME="1.1-android"
VER_CODE="2"
APK_NAME="宅家KTV-安卓版-v1.1.apk"

w() { cygpath -w "$1"; }
export JAVA_HOME="$(cygpath -w "$TOOLS/jdk-17.0.21.1+2")"
export PATH="$TOOLS/jdk-17.0.21.1+2/bin:$PATH"

echo "[1/7] 清理并编译资源"
rm -rf "$OUT"
mkdir -p "$OUT/classes" "$OUT/dex" "$OUT/res" "$OUT/gen" "$OUT/apk"
"$BT/aapt2.exe" compile --dir "$(w "$SRC_DIR/res")" -o "$(w "$OUT/res/res.zip")"

echo "[2/7] 生成 R.java 并链接资源"
"$BT/aapt2.exe" link -o "$(w "$OUT/apk/unsigned.apk")" -I "$(w "$PLAT")" \
  --manifest "$(w "$SRC_DIR/AndroidManifest.xml")" -A "$(w "$SRC_DIR/assets")" \
  --java "$(w "$OUT/gen")" --min-sdk-version 26 --target-sdk-version 28 \
  --version-code "$VER_CODE" --version-name "$VER_NAME" \
  "$(w "$OUT/res/res.zip")"

echo "[3/7] javac 编译 Java 源码"
SRCS=$(find "$SRC_DIR/src" "$OUT/gen" -name "*.java" | while read -r f; do printf '%s\n' "$(w "$f")"; done)
"$JDK/javac.exe" -encoding UTF-8 -nowarn -classpath "$(w "$PLAT")" -d "$(w "$OUT/classes")" $SRCS > "$OUT/javac.log" 2>&1 || { cat "$OUT/javac.log"; exit 1; }

echo "[4/7] jar + d8 生成 classes.dex"
"$JDK/jar.exe" cf "$(w "$OUT/app.jar")" -C "$(w "$OUT/classes")" .
"$BT/d8.bat" --release --lib "$(w "$PLAT")" --min-api 26 --output "$(w "$OUT/dex")" "$(w "$OUT/app.jar")" > "$OUT/d8.log" 2>&1 || { cat "$OUT/d8.log"; exit 1; }

echo "[5/7] 把 classes.dex 放进 APK"
/c/Users/shenqi/AppData/Local/Programs/Python/Python310/python.exe - "$(w "$OUT/apk/unsigned.apk")" "$(w "$OUT/dex/classes.dex")" "$(w "$OUT/apk/unaligned.apk")" <<'PY'
import sys, shutil, zipfile
src, dex, dst = sys.argv[1], sys.argv[2], sys.argv[3]
shutil.copyfile(src, dst)
with zipfile.ZipFile(dst, 'a', zipfile.ZIP_DEFLATED) as z:
    z.write(dex, 'classes.dex')
print('classes.dex added')
PY

echo "[6/7] zipalign + 签名"
"$BT/zipalign.exe" -f -p 4 "$(w "$OUT/apk/unaligned.apk")" "$(w "$OUT/apk/aligned.apk")"
KS="$SRC_DIR/zhaijia.keystore"
if [ ! -f "$KS" ]; then
  "$JDK/keytool.exe" -genkeypair -keystore "$(w "$KS")" -alias zhaijia -keyalg RSA -keysize 2048 -validity 10000 \
    -storepass android -keypass android -dname "CN=ZhaiJiaKTV,O=ShenQi,C=CN" >/dev/null 2>&1
  echo "已生成签名密钥 zhaijia.keystore"
fi
JAVA_HOME="$(cygpath -w "$TOOLS/jdk-17.0.21.1+2")" "$BT/apksigner.bat" sign --ks "$(w "$KS")" --ks-key-alias zhaijia \
  --ks-pass pass:android --key-pass pass:android --v1-signing-enabled true --v2-signing-enabled true \
  --out "$(w "$OUT/apk/signed.apk")" "$(w "$OUT/apk/aligned.apk")" > "$OUT/sign.log" 2>&1 || { cat "$OUT/sign.log"; exit 1; }

echo "[7/7] 输出"
mkdir -p "$DIST"
cp -f "$OUT/apk/signed.apk" "$DIST/$APK_NAME"
ls -la "$DIST/$APK_NAME"
echo "BUILD OK: $DIST/$APK_NAME"
