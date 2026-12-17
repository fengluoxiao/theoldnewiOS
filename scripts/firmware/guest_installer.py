"""Build our small ARMv6 guest helper with the pinned upstream legacy linker.

No imported SDK/firmware is distributed. The self-authored libSystem link stub
lists only public functions used here. The resulting helper runs through TCI.
"""
from pathlib import Path
import hashlib
import struct


def legacy_seal(original):
    """Ad-hoc seal for our own executable, using iOS3's v0 SHA1 CodeDirectory."""
    data=bytearray(original)
    if struct.unpack_from('<I',data)[0]!=0xfeedface:
        raise ValueError('Expected own ARM32 Mach-O')
    count,size=struct.unpack_from('<II',data,16)
    pos=28;linkedit=None;signature=None;first_data=len(data)
    for _ in range(count):
        command,length=struct.unpack_from('<II',data,pos)
        if length<8 or pos+length>28+size:raise ValueError('Invalid helper commands')
        if command==1:
            if data[pos+8:pos+24].split(b'\0')[0]==b'__LINKEDIT':linkedit=pos
            for i in range(struct.unpack_from('<I',data,pos+48)[0]):
                offset=struct.unpack_from('<I',data,pos+56+i*68+40)[0]
                if offset:first_data=min(first_data,offset)
        if command==0x1d:signature=pos
        pos+=length
    if linkedit is None:raise ValueError('Missing helper linkedit')
    if signature is not None:
        old_offset,old_size=struct.unpack_from('<II',data,signature+8)
        if old_offset+old_size!=len(data):raise ValueError('Unexpected existing signature placement')
        del data[old_offset:]
    else:
        if 28+size+16>first_data:raise ValueError('No room for helper signature command')
        signature=28+size
        struct.pack_into('<II',data,16,count+1,size+16)
    offset=(len(data)+15)&~15;data.extend(bytes(offset-len(data)))
    identifier=b'com.fengluoxiao.firmware.guest-installer\0'
    hash_offset=(44+len(identifier)+3)&~3
    slots=(offset+4095)//4096;directory_size=hash_offset+20*slots
    blob_size=20+directory_size;padded_size=(blob_size+15)&~15
    struct.pack_into('<4I',data,signature,0x1d,16,offset,padded_size)
    file_offset=struct.unpack_from('<I',data,linkedit+32)[0]
    file_size=offset+padded_size-file_offset
    struct.pack_into('<I',data,linkedit+28,(file_size+4095)&~4095)
    struct.pack_into('<I',data,linkedit+36,file_size)
    hashes=b''.join(hashlib.sha1(data[p:min(p+4096,offset)]).digest() for p in range(0,offset,4096))
    directory=struct.pack('>9I4BI',0xfade0c02,directory_size,0x20001,2,hash_offset,44,0,slots,offset,20,1,0,12,0)
    directory+=identifier+bytes(hash_offset-44-len(identifier))+hashes
    blob=struct.pack('>5I',0xfade0cc0,blob_size,1,0,20)+directory
    result=bytes(data)+blob+bytes(padded_size-len(blob))
    verify_legacy_seal(result)
    return result


def verify_legacy_seal(data):
    position=28;signature=None
    for _ in range(struct.unpack_from('<I',data,16)[0]):
        command,size=struct.unpack_from('<II',data,position)
        if command==0x1d:signature=struct.unpack_from('<II',data,position+8)
        position+=size
    if not signature:raise ValueError('Missing legacy code signature')
    offset,size=signature
    magic,length,count,kind,directory=struct.unpack_from('>5I',data,offset)
    if (magic,count,kind)!=(0xfade0cc0,1,0) or length>size:raise ValueError('Invalid signature container')
    start=offset+directory
    fields=struct.unpack_from('>9I4BI',data,start)
    magic,length,version,flags,hashes,identifier,special,slots,limit,hash_size,hash_type,platform,page,spare=fields
    if (magic,version,flags,special,limit,hash_size,hash_type,page)!=(0xfade0c02,0x20001,2,0,offset,20,1,12):
        raise ValueError('Unexpected legacy CodeDirectory ABI')
    if start+length>offset+size or slots!=(limit+4095)//4096:raise ValueError('Invalid code slot extent')
    for i in range(slots):
        expected=hashlib.sha1(data[i*4096:min((i+1)*4096,limit)]).digest()
        if data[start+hashes+i*20:start+hashes+(i+1)*20]!=expected:raise ValueError('Helper code seal mismatch')


def build(root, source, work, run, env):
    out = Path(work)/'guest-installer'
    out.mkdir(exist_ok=True)
    tool = out/'machotool'
    run(['xcrun', '--sdk', 'macosx', 'clang', '-O2', source/'contrib/armv6-toolchain/machotool.c', '-o', tool], env=env)
    stub = out/'libSystem.tbd'
    stub.write_text('''--- !tapi-tbd-v3
archs: [ armv7 ]
platform: ios
install-name: /usr/lib/libSystem.B.dylib
current-version: 125.2.1
compatibility-version: 1.0.0
exports:
  - archs: [ armv7 ]
    symbols: [ _dlopen, _dlsym, _write, __exit ]
...
''')
    obj=out/'install.o'
    run(['xcrun', 'clang', '-target', 'armv6-apple-ios5.0', '-marm', '-O2', '-fno-stack-protector',
         '-fno-builtin', '-nostdinc', '-c', root/'firmware/guest/install.c', '-o', obj], env=env)
    run([tool,'subtype',obj,'9'], env=env)
    helper=out/'install-guest'
    run(['xcrun','ld','-arch','armv7','-execute','-platform_version','ios','9.0','9.0',
         '-no_function_starts','-no_data_in_code_info','-no_uuid','-e','__start',
         '-L'+str(out),'-lSystem',obj,'-o',helper],env=env)
    run([tool,'mkold',helper,'--subtype','6'],env=env)
    helper.write_bytes(legacy_seal(helper.read_bytes()))
    run(['codesign','--display','--verbose=4',helper],env=env)
    print('Own ARMv6 helper legacy v0 SHA1 page seal verified; no guest executed.',flush=True)
    data=helper.read_bytes()
    magic,cpu,subtype,kind=struct.unpack_from('<4I',data)
    if (magic,cpu,subtype,kind)!=(0xfeedface,12,6,2):
        raise RuntimeError('Guest installer must remain ARMv6 Mach-O executable data')
    position=28;commands=[]
    for _ in range(struct.unpack_from('<I',data,16)[0]):
        command,size=struct.unpack_from('<II',data,position);commands.append(command);position+=size
    if 5 not in commands or 0x80000028 in commands:
        raise RuntimeError('Guest installer requires legacy LC_UNIXTHREAD entry')
    return helper
