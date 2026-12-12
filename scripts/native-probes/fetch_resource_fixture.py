"""Read SHA-pinned support data privately; never run a private Actions job."""
from pathlib import Path
import hashlib,json,os,shlex,subprocess,tempfile,urllib.request,zipfile

ROOT=Path(__file__).resolve().parents[2]
selected=set(json.loads(os.environ.get('OLDNEWIOS_CUSTOM_CASES') or os.environ.get('OLDNEWIOS_PROBE_CASES','[]')))
records=json.loads((ROOT/'scripts/native-probes/public-manifest.json').read_text())
wanted={r['resource_pack'] for r in records if r['fixture'] in selected and r.get('resource_pack')}
if os.environ.get('OLDNEWIOS_API_ONLY')=='1' or not wanted:
    print('No private resource fixture required for this selection.');raise SystemExit(0)
assert wanted=={'Music-iOS9.3.2-original-frameworks-v5.zip'},'No unpinned resource imports'
key=os.environ.get('OLDNEWIOS_PRIVATE_FIXTURE_KEY')
if not key:raise SystemExit('Missing read-only fixture credential; cannot claim an original-resource regression')
commit='19271bece7dae80c0d7e0dcaa360f63574cda2f9'
digest='6050a4d8d9717dda64d5be1fdb91d017292c73909b6e037f1276b7dccf366759'
parts=[(94371840, '9e353b35c179bffe40abca2e351dbd9baf238bce90e72607bb40ba352bce91b5'), (94371840, '2306191655ce75939e594c2ba2be315f3622f997e890282e9d6fff208d7458df'), (44996322, '0ee5b91ac9215a0844d6cc51c78e21c1e67a04f4aa2c034e315e291d0478b4c5')]
destination=ROOT/'build/native-probes/resource-packs/Music-iOS9.3.2-original-frameworks-v4.zip'
destination.parent.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory(prefix='oldnewios-private-resources-') as temporary:
    temporary=Path(temporary);private=temporary/'deploy-key';private.write_text(key);private.chmod(0o600)
    headers={'User-Agent':'OldNewiOS-resource-fixture','Accept':'application/vnd.github+json'}
    token=os.environ.get('GITHUB_TOKEN')
    if token:headers['Authorization']='Bearer '+token
    request=urllib.request.Request('https://api.github.com/meta',headers=headers)
    with urllib.request.urlopen(request,timeout=30)as response:host_keys=json.load(response)['ssh_keys']
    known=temporary/'known-hosts';known.write_text(''.join('github.com '+item+'\n[ssh.github.com]:443 '+item+'\n'for item in host_keys))
    env=dict(os.environ,GIT_TERMINAL_PROMPT='0',GIT_SSH_COMMAND=shlex.join(['ssh','-i',str(private),'-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(known)]))
    checkout=temporary/'repository'
    subprocess.run(['git','init','--quiet',str(checkout)],check=True)
    subprocess.run(['git','-C',str(checkout),'remote','add','origin','ssh://git@ssh.github.com:443/fengluoxiao666/theoldnewiOS-private-tests.git'],check=True)
    subprocess.run(['git','-C',str(checkout),'config','remote.origin.promisor','true'],check=True)
    subprocess.run(['git','-C',str(checkout),'config','remote.origin.partialclonefilter','blob:none'],check=True)
    subprocess.run(['git','-C',str(checkout),'fetch','--quiet','--depth=1','--filter=blob:none','origin',commit],env=env,check=True)
    combined=hashlib.sha256();total=0
    with destination.open('wb') as output:
        for index,(size,expected) in enumerate(parts):
            process=subprocess.Popen(['git','-C',str(checkout),'show',commit+':resources/original-ui/'+destination.name+'.part'+str(index)],env=env,stdout=subprocess.PIPE)
            current=hashlib.sha256();count=0
            while chunk:=process.stdout.read(1024*1024):
                current.update(chunk);combined.update(chunk);count+=len(chunk);output.write(chunk)
            assert process.wait()==0 and count==size and current.hexdigest()==expected,'Private framework part mismatch'
            total+=count
    overlay=destination.with_name('Music-iOS9.3.2-online-ui-overlay-v5.zip')
    data=subprocess.check_output(['git','-C',str(checkout),'show',commit+':resources/original-ui/'+overlay.name],env=env)
    assert len(data)==758815 and hashlib.sha256(data).hexdigest()=='e3cf1facac55e59ccf279673e0ceab5106f079b63f402b7cc18eac25f94dc83a'
    overlay.write_bytes(data)
assert combined.hexdigest()==digest and total==sum(size for size,_ in parts)
with zipfile.ZipFile(destination) as archive:
    entries=archive.infolist();names=[entry.filename for entry in entries]
    assert len(names)==len(set(names)),'Duplicate resource paths'
    assert all(name.split('/')[0]in {'Library','System','.DS_Store'} and '..'not in name.split('/') and not name.startswith('/')for name in names),'Unexpected resource root/path; production import would reject this fixture'
    assert sum(entry.file_size for entry in entries)<=1024**3,'Resource fixture exceeds production import bound'
    assert archive.getinfo('System/Library/dyld/dyld_shared_cache_armv7').file_size==526370818
from merge_resource_fixture import merge
merged=destination.with_name('Music-iOS9.3.2-original-frameworks-v5.zip')
merge(destination,overlay,merged)
assert hashlib.sha256(merged.read_bytes()).hexdigest()=='c76ac2fd0a00120319077bff786cac78fe56e8d1552a16e3b7491e89ac298fe8'
print('Verified private original framework/cache resource fixture; payload is excluded from public artifacts. Original UI still requires application evidence.')
