from pathlib import Path
import plistlib,sys,zipfile
root=Path(sys.argv[1]);root.mkdir(parents=True,exist_ok=True)
info={'CFBundleIdentifier':'example.fixture','CFBundleExecutable':'Fixture','MinimumOSVersion':'3.0'}
for name in ('valid','missing-executable','traversal','two-apps','newer'):
    with zipfile.ZipFile(root/(name+'.ipa'),'w',zipfile.ZIP_DEFLATED) as z:
        current=dict(info,MinimumOSVersion='8.0') if name=='newer' else info
        z.writestr('Payload/Fixture.app/Info.plist',plistlib.dumps(current))
        if name!='missing-executable':z.writestr('Payload/Fixture.app/Fixture',b'fixture metadata only; never executed')
        if name=='traversal':z.writestr('../escape',b'no')
        if name=='two-apps':z.writestr('Payload/Other.app/Info.plist',plistlib.dumps(info))
