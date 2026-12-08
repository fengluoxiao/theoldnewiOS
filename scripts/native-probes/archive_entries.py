from pathlib import Path
import hashlib,json,plistlib,struct,zipfile,zlib

def local_entries(raw):
    entries=[]; offset=0; error=None
    while raw[offset:offset+4] == b'PK\x03\x04':
        if offset+30>len(raw): return entries, 'truncated local header'
        _,version,flags,method,time,date,crc,compressed,size,nlen,xlen=struct.unpack_from('<I5H3I2H',raw,offset)
        name=raw[offset+30:offset+30+nlen].decode('utf-8' if flags&0x800 else 'cp437')
        start=offset+30+nlen+xlen
        if flags&1:return entries, 'ZIP encrypted entry: '+name
        try:
            if method==8 and flags&8:
                decoder=zlib.decompressobj(-15);chunks=[];cursor=start;length=0
                while not decoder.eof and cursor<len(raw):
                    chunk=raw[cursor:cursor+65536];out=decoder.decompress(chunk);chunks.append(out);length+=len(out)
                    if length>512*1024*1024:raise ValueError('entry too large')
                    cursor+=len(chunk)-len(decoder.unused_data)
                if not decoder.eof:raise ValueError('truncated deflate stream')
                content=b''.join(chunks);end=cursor
            else:
                blob=raw[start:start+compressed]
                if len(blob)!=compressed:raise ValueError('truncated entry data')
                if method==0:content=blob
                elif method==8:content=zlib.decompress(blob,-15)
                else:raise ValueError('unsupported compression '+str(method))
                end=start+compressed
            if flags&8:
                descriptor=end+4 if raw[end:end+4]==b'PK\x07\x08' else end
                crc,compressed,size=struct.unpack_from('<III',raw,descriptor);end=descriptor+12
            if zlib.crc32(content)&0xffffffff!=crc:raise ValueError('CRC mismatch')
            if len(content)!=size:raise ValueError('uncompressed size mismatch')
            entries.append((name,content,time,date));offset=end
        except Exception as exc:
            return entries, name+': '+str(exc)
    if raw[offset:offset+4] not in [b'PK\x01\x02',b'PK\x05\x06']:
        error='missing central directory after complete local entries'
    return entries,error
