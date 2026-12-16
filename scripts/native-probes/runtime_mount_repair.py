"""Apply runner-images15416 only to observed iOS27-era fallback mounts.

An affected runtime can be remounted beneath unrelated iOS simulators (Apple
191574717). This repairs the disposable CI image, never runs non-iOS apps and
never touches a developer Mac. It is not a compatibility test or proof of the
cause of an earlier install timeout.
Reference: https://github.com/actions/runner-images/pull/15416
"""
from pathlib import Path
import json
import os
import re
import time
import uuid


def fallbacks(inventory):
    return [entry for entry in inventory.values()
            if 'Cryptex' in entry.get('kind','')
            and entry.get('version','').startswith('27.')
            and entry.get('mountPath','').startswith('/Library/Developer/CoreSimulator/Volumes/')]


def repair(module,output):
    allowed=(os.environ.get('GITHUB_ACTIONS')=='true'
             and os.environ.get('GITHUB_REPOSITORY')=='fengluoxiao/theoldnewiOS'
             and os.environ.get('OLDNEWIOS_EPHEMERAL_SIM_RESET')=='true'
             and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted'
             and os.uname().sysname=='Darwin')
    if not allowed:raise RuntimeError('Runtime repair requires an attested disposable macOS runner')
    run=module.run
    def inventory():return json.loads(run('xcrun','simctl','runtime','list','--json',timeout=30).stdout)
    before=inventory();(output/'runtime-repair-before.json').write_text(json.dumps(before,indent=2)+'\n')
    affected=fallbacks(before)
    report=dict(reference='actions/runner-images15416; Apple191574717',repairs=[],
                evidence='Host runtime registrations only; no application/compatibility pass')
    if not affected:
        report['status']='no matching fallback mounts'
        (output/'runtime-repair.json').write_text(json.dumps(report,indent=2)+'\n');return
    clones=output/'runtime-repair';clones.mkdir(exist_ok=True)
    builds=sorted({entry['build']for entry in affected})
    try:
        for build in builds:
            if not re.fullmatch(r'[A-Za-z0-9]+',build):raise ValueError('Invalid simulator build identifier')
            registrations=[entry for entry in before.values()if entry.get('build')==build]
            asset=Path(registrations[0]['path']).resolve()
            if not asset.is_relative_to(Path('/System/Library/AssetsV2')):
                raise ValueError('Fallback runtime asset is outside MobileAsset storage')
            # The original DMG must be cloned before simctl purges its asset.
            # APFS clone avoids copying multiple gigabytes of runtime data.
            paths=run('sudo','/usr/bin/find',asset,'-type','f','-name','*.dmg','-size','+100M',timeout=30).stdout.splitlines()
            if len(paths)!=1:raise RuntimeError('Expected one original runtime DMG inside its asset')
            original=Path(paths[0]).resolve()
            if not original.is_relative_to(asset):raise ValueError('Runtime DMG escaped its named asset')
            clone=(clones/(build+'.dmg')).resolve()
            if not clone.is_relative_to(clones.resolve())or clone.exists():raise ValueError('Unsafe or existing runtime clone')
            run('sudo','/bin/cp','-c',original,clone,timeout=45)
            run('sudo','/usr/sbin/chown',str(os.getuid()),clone,timeout=15)
            item=dict(build=build,original_registrations=[entry['identifier']for entry in registrations],phase='purge')
            report['repairs'].append(item)
            deadline=time.monotonic()+150;waits=0
            while True:
                current=[entry for entry in inventory().values()if entry.get('build')==build]
                asset_left=original.exists()
                if not current and not asset_left:break
                if time.monotonic()>deadline:raise RuntimeError('Fallback runtime asset purge did not finish')
                if current:
                    for entry in current:
                        if not entry.get('version','').startswith('27.'):raise ValueError('Refusing to change an older runtime')
                        identifier=entry['identifier'];uuid.UUID(identifier)
                        result=run('xcrun','simctl','runtime','delete',identifier,timeout=30,check=False)
                        # Apple documents30 for a retained MobileAsset, which
                        # is retried only within this bounded purge operation.
                        if result.returncode not in (0,30):result.check_returncode()
                elif waits and waits%3==0:
                    run('xcrun','simctl','runtime','scan-and-mount',timeout=30)
                waits+=1;time.sleep(5)
            item['phase']='register-disk-image'
            run('xcrun','simctl','runtime','add',clone,timeout=120)
            clone.unlink()
        # Make the service re-read plain disk-image registrations, following
        # the official image repair. All simulators are still shut down here.
        run('sudo','launchctl','kickstart','-k','system/com.apple.CoreSimulator.simdiskimaged',timeout=30)
        deadline=time.monotonic()+120
        while True:
            after=inventory()
            good=all(len(entries:=[entry for entry in after.values()if entry.get('build')==build])==1
                     and entries[0].get('kind')=='Disk Image'and entries[0].get('state')=='Ready'
                     for build in builds)
            if good:break
            if time.monotonic()>deadline:raise RuntimeError('Repaired runtime registrations are not ready')
            time.sleep(5)
        if fallbacks(after):raise RuntimeError('A matching fallback runtime mount remains')
        (output/'runtime-repair-after.json').write_text(json.dumps(after,indent=2)+'\n')
        for item in report['repairs']:item['phase']='ready-disk-image'
        report['status']='observed fallback mounts re-registered as plain disk images'
    except Exception as error:
        report.update(status='failed',error=str(error));raise
    finally:
        (output/'runtime-repair.json').write_text(json.dumps(report,indent=2)+'\n')
