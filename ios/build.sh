#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p App/Assets.xcassets/AppIcon.appiconset
python3 - <<'PY'
import base64,re,pathlib
s=pathlib.Path('App/index.html').read_text()
m=re.search(r'data:image/[^;]+;base64,([A-Za-z0-9+/=]+)',s)
pathlib.Path('/tmp/cyper-wallpaper').write_bytes(base64.b64decode(m[1]))
PY
sips -s format png -z 1024 1024 /tmp/cyper-wallpaper --out App/Assets.xcassets/AppIcon.appiconset/Icon.png
printf '%s' '{"images":[{"filename":"Icon.png","idiom":"universal","platform":"ios","size":"1024x1024"}],"info":{"author":"xcode","version":1}}' > App/Assets.xcassets/AppIcon.appiconset/Contents.json
printf '%s' '{"info":{"author":"xcode","version":1}}' > App/Assets.xcassets/Contents.json
xcodegen generate
xcodebuild -project CyperTriding.xcodeproj -scheme CyperTriding -configuration Release -sdk iphoneos -destination 'generic/platform=iOS' -derivedDataPath build CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO build
rm -rf dist
mkdir -p dist/Payload
cp -R build/Build/Products/Release-iphoneos/CyperTriding.app dist/Payload/
(cd dist && /usr/bin/zip -qry Cyper-Triding.ipa Payload)
/usr/bin/unzip -t dist/Cyper-Triding.ipa
