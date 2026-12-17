from pathlib import Path
import plistlib,sys,zipfile,struct,hashlib,stat
root=Path(sys.argv[1]);root.mkdir(parents=True,exist_ok=True)
info={'CFBundleIdentifier':'example.fixture','CFBundleExecutable':'Fixture','MinimumOSVersion':'3.0'}

def write_executable(z,path,data):
    entry=zipfile.ZipInfo(path)
    entry.create_system=3
    entry.external_attr=(stat.S_IFREG|0o755)<<16
    z.writestr(entry,data)

for name in ('valid','missing-executable','traversal','two-apps','newer'):
    with zipfile.ZipFile(root/(name+'.ipa'),'w',zipfile.ZIP_DEFLATED) as z:
        current=dict(info,MinimumOSVersion='8.0') if name=='newer' else info
        z.writestr('Payload/Fixture.app/Info.plist',plistlib.dumps(current))
        if name!='missing-executable':write_executable(z,'Payload/Fixture.app/Fixture',b'fixture metadata only; never executed')
        if name=='traversal':z.writestr('../escape',b'no')
        if name=='two-apps':z.writestr('Payload/Other.app/Info.plist',plistlib.dumps(info))
complete=(root/'valid.ipa').read_bytes()
(root/'truncated.ipa').write_bytes(complete[:-22])
(root/'empty.ipa').write_bytes(b'')
(root/'not-zip.ipa').write_bytes(b'<html>This is not an application archive</html>')
if len(sys.argv)>2:
    # A synthetic app binary, never run here. Give its seal a missing resource slot.
    original=bytearray(16384);struct.pack_into('<7I',original,0,0xfeedface,12,6,2,3,128,0)
    struct.pack_into('<II16s8I',original,28,1,56,b'__TEXT',0x1000,4096,0,4096,7,5,0,0)
    struct.pack_into('<II16s8I',original,84,1,56,b'__LINKEDIT',0x2000,12288,4096,12288,7,1,0,0)
    struct.pack_into('<4I',original,140,0x1d,16,16384,0)
    pos=28;link=None
    for _ in range(struct.unpack_from('<I',original,16)[0]):
        cmd,size=struct.unpack_from('<II',original,pos)
        if cmd==0x1d:sigcmd=pos;off,_=struct.unpack_from('<II',original,pos+8)
        if cmd==1 and original[pos+8:pos+24].split(b'\0')[0]==b'__LINKEDIT':link=pos
        pos+=size
    assert link is not None
    data=bytearray(original[:off]);ident=b'example.fixture\0'
    info_xml=plistlib.dumps(info)
    requirement=struct.pack('>3I',0xfade0c01,12,0)
    xml_entitlement=b'\xfa\xde\x71\x71'+struct.pack('>I',8+len(info_xml))+info_xml
    der_entitlement=struct.pack('>2I',0xfade7172,8)
    prefix=(44+len(ident)+3)&~3;special=5;hashoff=prefix+special*20;slots=(off+4095)//4096
    cdsize=hashoff+slots*20;index_bytes=12+4*8
    total=index_bytes+cdsize+len(requirement)+len(xml_entitlement)+len(der_entitlement);padded=(total+15)&~15
    struct.pack_into('<II',data,sigcmd+8,off,padded)
    fileoff=struct.unpack_from('<I',data,link+32)[0];filesize=off+padded-fileoff
    struct.pack_into('<I',data,link+28,(filesize+4095)&~4095);struct.pack_into('<I',data,link+36,filesize)
    cd=bytearray(cdsize);struct.pack_into('>9I4BI',cd,0,0xfade0c02,cdsize,0x20001,2,hashoff,44,special,slots,off,20,1,0,12,0)
    cd[44:44+len(ident)]=ident
    for slot,payload in ((1,info_xml),(2,requirement),(3,b'missing resource manifest'),(4,xml_entitlement),(5,der_entitlement)):
        cd[hashoff-slot*20:hashoff-(slot-1)*20]=hashlib.sha1(payload).digest()
    for i in range(slots):cd[hashoff+i*20:hashoff+(i+1)*20]=hashlib.sha1(data[i*4096:min((i+1)*4096,off)]).digest()
    req_offset=index_bytes+cdsize;xml_offset=req_offset+len(requirement);der_offset=xml_offset+len(xml_entitlement)
    blob=struct.pack('>11I',0xfade0cc0,total,4,0,index_bytes,2,req_offset,4,xml_offset,5,der_offset)+cd+requirement+xml_entitlement+der_entitlement
    data+=blob+bytes(padded-len(blob))
    with zipfile.ZipFile(root/'seal-source.ipa','w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('Payload/Fixture.app/Info.plist',info_xml)
        write_executable(z,'Payload/Fixture.app/Fixture',data)
        z.writestr('Payload/Fixture.app/asset.txt',b'unchanged fixture resource')
        z.writestr('outside.txt',b'archive member preserved')
