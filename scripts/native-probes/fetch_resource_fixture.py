"""Read SHA-pinned support data privately; never run a private Actions job."""
from pathlib import Path
import hashlib,json,os,shlex,subprocess,tempfile,urllib.request,zipfile

ROOT=Path(__file__).resolve().parents[2]
selected=set(json.loads(os.environ.get('OLDNEWIOS_CUSTOM_CASES') or os.environ.get('OLDNEWIOS_PROBE_CASES','[]')))
records=json.loads((ROOT/'scripts/native-probes/public-manifest.json').read_text())
wanted={r['resource_pack'] for r in records if r['fixture'] in selected and r.get('resource_pack')}
if os.environ.get('OLDNEWIOS_API_ONLY')=='1' or not wanted:
    print('No private resource fixture required for this selection.');raise SystemExit(0)
assert wanted=={'Music-iOS9.3.2-original-frameworks-v3.zip'},'No unpinned resource imports'
key=os.environ.get('OLDNEWIOS_PRIVATE_FIXTURE_KEY')
if not key:raise SystemExit('Missing read-only fixture credential; cannot claim an original-resource regression')
commit='2b8db0ee3bead6034875cf749283e7ca95da8a56'
digest='a3e940d56a0577827c72d8ca68c8b2a53038de6bc6ac2bfb072748e09c088733'
parts=[(94371840, '5bbd18b17ba27f581ab6032925264f4ef47603ec0c8670a9788b042b6190b5a0'), (94371840, 'f7cf3b0792ca40d87cf9c5a5366102f6ffff6c0a575329b61e0d81241e29d1f1'), (45979727, '94eb6a32169b78b34a80debb264bed294c1a70fee0740a50f16c4a62671b86d8')]
destination=ROOT/'build/native-probes/resource-packs/Music-iOS9.3.2-original-frameworks-v3.zip'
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
assert combined.hexdigest()==digest and total==234723407
with zipfile.ZipFile(destination) as archive:
    entries=archive.infolist();names=[entry.filename for entry in entries]
    assert len(names)==len(set(names)),'Duplicate resource paths'
    assert all(name.split('/')[0]in {'Library','System','.DS_Store'} and '..'not in name.split('/') and not name.startswith('/')for name in names),'Unexpected resource root/path; production import would reject this fixture'
    assert sum(entry.file_size for entry in entries)<=1024**3,'Resource fixture exceeds production import bound'
    assert archive.getinfo('System/Library/dyld/dyld_shared_cache_armv7').file_size==526370818
print('Verified private original framework/cache resource fixture; payload is excluded from public artifacts. Original UI still requires application evidence.')
