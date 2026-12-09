"""Build once, exercise disjoint application sets on two native iOS27 devices.

Each lane owns its simulator, sandbox, process and reports. Concurrent frame
rates are observations under contention, not isolated performance benchmarks.
"""
from pathlib import Path
import json, os, subprocess, sys, time
from simulator_probe import ROOT, RUNTIME, REPORTS, call, selected_cases, ensure_fixtures, prepare_device, stop_host, compiled_commit, sign_host, error_text


def partition(cases):
    groups=[[],[]]
    loads=[0,0]
    for case in sorted(cases,key=lambda case:-case[2]):
        lane=min(range(2),key=lambda index:loads[index])
        groups[lane].append(case)
        loads[lane]+=case[2]
    return groups


def run():
    selection=os.environ.get('OLDNEWIOS_PROBE_SELECTION','compatibility-batch')
    cases=selected_cases(selection)
    ensure_fixtures(cases)
    groups=partition(cases)
    assert sorted(case[0] for group in groups for case in group)==sorted(case[0] for case in cases)
    app=RUNTIME/'build/host-iphonesimulator/Build/Products/Release-iphonesimulator/OldNewiOS.app'
    sign_host()
    original=json.loads((REPORTS/'device.json').read_text())
    assert '.iOS-27-' in original['runtime']
    devices=[original]
    processes=[]
    handles=[]
    outcomes=[]
    codes=[]
    try:
        type_id=original.get('deviceTypeIdentifier')
        if not type_id:
            # The name is observed in simctl's selected-device inventory.
            types=json.loads(call('xcrun','simctl','list','devicetypes','--json'))['devicetypes']
            matches=[item['identifier'] for item in types if item['name']==original['name']]
            assert len(matches)==1,'Cannot determine the selected iPhone simulator device type'
            type_id=matches[0]
        udid=call('xcrun','simctl','create','OldNewiOS parallel lane 2',type_id,original['runtime'])
        devices.append(dict(original,udid=udid,name='OldNewiOS parallel lane 2',state='Shutdown'))
        plan=dict(selection=selection,concurrent_devices=2,builds=1,
                  core_commit=compiled_commit(),
                  performance_scope='shared host contention; not an isolated FPS benchmark',
                  lanes=[dict(device=device,apps=[case[0] for case in group])
                         for device,group in zip(devices,groups)])
        (REPORTS/'parallel-plan.json').write_text(json.dumps(plan,indent=2)+'\n')
        print(json.dumps(plan,indent=2),flush=True)
        prepared=[]
        # CoreSimulator installation/boot is serialized. Only guest execution
        # is concurrent, avoiding service contention during device setup.
        for index,(device,group) in enumerate(zip(devices,groups),1):
            lane=f'lane-{index}'
            folder=REPORTS/lane;folder.mkdir(exist_ok=True)
            (folder/'device.json').write_text(json.dumps(device,indent=2)+'\n')
            try:prepare_device(folder)
            except Exception as error:
                codes.append(1)
                failed=[dict(app=case[0],execution_receipt_passed=False,
                             harness_stage='device preparation',harness_error=str(error),
                             stderr=error_text(error,'stderr'),stdout=error_text(error,'stdout')) for case in group]
                (folder/'results.json').write_text(json.dumps(failed,indent=2)+'\n')
                for result,case in zip(failed,group):
                    target=folder/Path(case[0]).stem;target.mkdir(exist_ok=True)
                    (target/'result.json').write_text(json.dumps(result,indent=2)+'\n')
                outcomes.extend(failed)
                print(lane,'preparation failed:',str(error),flush=True)
                continue
            prepared.append((index,group))
        for index,group in prepared:
            lane=f'lane-{index}'
            folder=REPORTS/lane
            env=dict(os.environ,OLDNEWIOS_REPORT_LANE=lane,OLDNEWIOS_PARALLEL_WORKER='1',
                     OLDNEWIOS_DEVICE_PREPARED='1',
                     OLDNEWIOS_PROBE_CASES=json.dumps([case[0] for case in group]))
            handle=(folder/'worker.log').open('w',encoding='utf-8');handles.append(handle)
            process=subprocess.Popen([sys.executable,'-u',str(ROOT/'simulator_probe.py'),'run'],
                                     env=env,stdout=handle,stderr=subprocess.STDOUT,cwd=ROOT)
            processes.append((index,process))
        progress={index:0 for index,_ in processes}
        started=time.monotonic()
        # A blocked simctl subprocess must not consume the whole Actions job
        # and prevent publication of the screenshots already collected.
        budget=max(900,max((sum(case[2] for case in group) for group in groups),default=0)+180)
        timed_out=False
        while any(process.poll() is None for _,process in processes):
            for index,_ in processes:
                log=(REPORTS/f'lane-{index}'/'worker.log').read_text(errors='replace')
                fresh=log[progress[index]:];progress[index]=len(log)
                for line in fresh.splitlines():
                    if line.startswith('Native command:') or 'captured' in line or 'probe failed' in line:
                        print(f'Lane {index}: {line[:1200]}',flush=True)
            if time.monotonic()-started>budget:
                timed_out=True
                print('Native observation workers exceeded the harness wall-time budget; preserve partial evidence.',flush=True)
                for _,process in processes:
                    if process.poll() is None:process.terminate()
                for _,process in processes:
                    try:process.wait(timeout=15)
                    except subprocess.TimeoutExpired:process.kill();process.wait()
                break
            time.sleep(5)
        for index,process in processes:
            codes.append(process.returncode)
            folder=REPORTS/f'lane-{index}'
            results=folder/'results.json'
            observed_results=json.loads(results.read_text()) if results.exists() else []
            outcomes.extend(observed_results)
            observed_names={item['app'] for item in observed_results}
            group=groups[index-1]
            for case in group:
                if case[0] in observed_names:continue
                target=folder/Path(case[0]).stem;target.mkdir(exist_ok=True)
                missing=dict(app=case[0],execution_receipt_passed=False,
                             harness_stage='observation worker',harness_timeout=timed_out,
                             harness_error='Worker ended without an application result; game failure is unestablished',
                             screenshots_collected=len(list(target.glob('frame-*.png'))))
                (target/'result.json').write_text(json.dumps(missing,indent=2)+'\n')
                outcomes.append(missing)
            print(f'Lane {index} exited with {process.returncode}',flush=True)
            print((folder/'worker.log').read_text(errors='replace')[-16000:],flush=True)
        (REPORTS/'results.json').write_text(json.dumps(outcomes,indent=2)+'\n')
        observed=[item['app'] for item in outcomes]
        assert sorted(observed)==sorted(case[0] for case in cases),'Missing or duplicate application results'
        if any(codes) or not all(item['execution_receipt_passed'] for item in outcomes):
            raise SystemExit('Native iOS27 batch recorded failures; inspect per-app reports')
    finally:
        for _,process in processes:
            if process.poll() is None:process.terminate()
        for _,process in processes:
            try:process.wait(timeout=15)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        for handle in handles:handle.close()
        for index in range(1,len(devices)+1):stop_host(REPORTS/f'lane-{index}')
        # Do not delay artifact publication behind simulator shutdown. The job
        # owns these ephemeral devices; final workflow cleanup handles them.


if __name__=='__main__':run()
