"""Read SHA-pinned support data privately; never run a private Actions job."""
from pathlib import Path
import hashlib,json,os,shlex,subprocess,tempfile,urllib.request

ROOT=Path(__file__).resolve().parents[2]
selected=set(json.loads(os.environ.get('OLDNEWIOS_CUSTOM_CASES') or os.environ.get('OLDNEWIOS_PROBE_CASES','[]')))
records=json.loads((ROOT/'scripts/native-probes/public-manifest.json').read_text())
wanted={r['resource_pack'] for r in records if r['fixture'] in selected and r.get('resource_pack')}
if os.environ.get('OLDNEWIOS_API_ONLY')=='1' or not wanted:
    print('No private resource fixture required for this selection.');raise SystemExit(0)
assert wanted=={'Music-iOS9.3.2-resources.zip'},'No unpinned resource imports'
key=os.environ.get('OLDNEWIOS_PRIVATE_FIXTURE_KEY')
if not key:raise SystemExit('Missing read-only fixture credential; cannot claim an original-resource regression')
commit='f9965fe93726ee7d25bb5c6f83289e50cbc1d045'
digest='49050262e379714b73bdc299d75bbc8f1877e0aca0c4fc3908e9c9e999889641'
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
    data=subprocess.check_output(['git','-C',str(checkout),'show',commit+':resources/Music-iOS9.3.2-resources.zip'],env=env)
assert hashlib.sha256(data).hexdigest()==digest and len(data)==9023079
destination=ROOT/'build/native-probes/resource-packs/Music-iOS9.3.2-resources.zip'
destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(data)
print('Verified private original support resource fixture; payload is excluded from public artifacts.')
