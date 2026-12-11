"""Read SHA-pinned support data privately; never run a private Actions job."""
from pathlib import Path
import hashlib,json,os,shlex,subprocess,tempfile,urllib.request

ROOT=Path(__file__).resolve().parents[2]
selected=set(json.loads(os.environ.get('OLDNEWIOS_CUSTOM_CASES') or os.environ.get('OLDNEWIOS_PROBE_CASES','[]')))
records=json.loads((ROOT/'scripts/native-probes/public-manifest.json').read_text())
wanted={r['resource_pack'] for r in records if r['fixture'] in selected and r.get('resource_pack')}
if os.environ.get('OLDNEWIOS_API_ONLY')=='1' or not wanted:
    print('No private resource fixture required for this selection.');raise SystemExit(0)
assert wanted=={'Music-iOS9.3.2-original-frameworks.zip'},'No unpinned resource imports'
key=os.environ.get('OLDNEWIOS_PRIVATE_FIXTURE_KEY')
if not key:raise SystemExit('Missing read-only fixture credential; cannot claim an original-resource regression')
commit='ad2736732314b8a0836849ec851bb3a3197690e1'
digest='7f6125c7262c8c9856f3b247236b35faef9e3947734c951dc91efbf127a2abe8'
parts=[(94371840,'d9c471406179216845da6d3dc9711228f3b18c6f895f1f404203791f29defa54'),
       (94371840,'b12f1c69e67775c727fae6515b0b00e7061268557527e9eda84361d0361ac946'),
       (56137270,'b845721bae2d2d95c6a154092fe82797625781e3b214f686f36c4ea902b5aa0e')]
destination=ROOT/'build/native-probes/resource-packs/Music-iOS9.3.2-original-frameworks.zip'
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
assert combined.hexdigest()==digest and total==244880950
print('Verified private original framework/cache resource fixture; payload is excluded from public artifacts. Original UI still requires application evidence.')
