"""Fast SDK compilation checks; no application/hardware success is implied."""
from pathlib import Path
import argparse
import subprocess

root=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--sdk',choices=['iphoneos','iphonesimulator'])
args=parser.parse_args()
for sdk,target in [('iphoneos','arm64-apple-ios27.0'),
                   ('iphonesimulator','arm64-apple-ios27.0-simulator')]:
    if args.sdk and args.sdk!=sdk:continue
    version=subprocess.check_output(['xcrun','--sdk',sdk,'--show-sdk-version'],text=True).strip()
    if not version.startswith('27.'):
        raise RuntimeError(f'iOS 27 SDK required: {sdk} is {version}')
    sdk_path=subprocess.check_output(['xcrun','--sdk',sdk,'--show-sdk-path'],text=True).strip()
    for source in sorted((root/'runtime/native').glob('*.m')):
        subprocess.check_call(['xcrun','--sdk',sdk,'clang','-target',target,'-isysroot',sdk_path,
                               '-fobjc-arc','-fblocks','-Werror=implicit-function-declaration',
                               '-fsyntax-only',str(source)])
        print(sdk,source.name,'SDK compilation passed',flush=True)
    music=root/'ios/Sources/ImportedMusic.swift'
    if music.exists():
        subprocess.check_call(['xcrun','--sdk',sdk,'swiftc','-typecheck','-parse-as-library',
                               '-swift-version','5','-target',target,'-sdk',sdk_path,str(music)])
        print(sdk,music.name,'SDK type checking passed',flush=True)
