#!/usr/bin/env python3
"""Run the authored ARM CPU fixture in an existing iOS27 TCTI engine."""
import argparse, hashlib, json, os, platform, plistlib, shutil, time, uuid, re
from pathlib import Path
import graphics_check as graphics
ROOT=Path(__file__).resolve().parents[2]
BUNDLE='com.fengluoxiao.oldnewios.cpu-host-probe'
EXPECTED=b'abcdefghijklmnopqrstuvwxyzzzE'
ORIGINAL=ROOT/'tests/firmware-backend-cpu.S'
if len(EXPECTED) != 29 or len(EXPECTED)-1 != 28: raise RuntimeError('CPU verdict must contain 28 checks plus E')

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,v): Path(p).write_text(json.dumps(v,indent=2,sort_keys=True)+'\n',encoding='utf-8')
def load_engine(p):
    r=json.loads(Path(p).read_text(encoding='utf-8'))
    if r.get('status')!='compiled-only; no engine/Simulator/ROM executed' or r.get('target')!='arm64-apple-ios27.0-simulator' or r.get('backend')!='tcti': raise RuntimeError('invalid production engine report')
    l=r.get('library',{}); lp=Path(l.get('path',''))
    if l.get('architecture')!='arm64' or l.get('platform')!=7 or not lp.is_file() or sha(lp)!=l.get('sha256'): raise RuntimeError('engine report library mismatch')
    return r,lp

def validate_completion(state):
    # The first native host boxed a C comparison as NSNumber(int), so its
    # legitimate execution marker is JSON 1. Accept only that exact legacy
    # form or true; all independent semantic/exit/join evidence remains strict.
    if not isinstance(state, dict):
        raise RuntimeError('CPU completion must be a state object')
    execution = state.get('guestCodeExecuted')
    executed = execution is True or (type(execution) is int and execution == 1)
    if (state.get('phase') != 'completed' or state.get('result') != 'pass' or
            state.get('semihost') != EXPECTED.decode() or
            state.get('expectedSemihost') != EXPECTED.decode() or
            type(state.get('engineExit')) is not int or state['engineExit'] != 0 or
            state.get('engineExited') is not True or
            state.get('engineJoined') is not True or
            state.get('engineStarted') is not True or not executed or
            state.get('appleFirmwareExecuted') is not False or
            state.get('requestedAccel') != 'tcg,thread=multi'):
        raise RuntimeError('CPU semantic completion failed: ' + json.dumps(state))
    return state


def derive(work,evidence):
    text=ORIGINAL.read_text(encoding='utf-8')
    old="""        mov     r0, #'E'\n        bl      .Lputc\n        mov     r0, #0x18                @ SYS_EXIT\n        ldr     r1, =0x20026             @ ADP_Stopped_ApplicationExit\n        svc     0x123456\n        b       .\n"""
    new="""        mov     r0, #'E'\n        bl      .Lputc\n        @ Host-owned shutdown barrier; CPU checks above remain unchanged.\n        mov     r0, #7                  @ SYS_READC\n        svc     0x123456\n        b       .\n"""
    if text.count(old)!=1: raise RuntimeError('CPU SYS_EXIT tail is not unique')
    out=work/'firmware-backend-cpu-derived.S'; out.write_text(text.replace(old,new,1),encoding='utf-8')
    save(evidence/'cpu-fixture.json',{'original_source':str(ORIGINAL),'original_sha256':sha(ORIGINAL),'original_normalized_sha256':hashlib.sha256(text.replace('\r\n','\n').encode()).hexdigest(),'derived_source':str(out),'derived_sha256':sha(out),'termination_adaptation':'unique SYS_EXIT replaced by SYS_READC barrier','expected_semihost':EXPECTED.decode(),'check_count':28,'apple_firmware_executed':False})
    return out

def compile_rom(engine_source,fixture,work,evidence):
    packer=Path(engine_source)/'tests/ipod/bare-rom.sh'; m=re.findall(r'(?ms)^image\(\) \{.*?^\}',packer.read_text(encoding='utf-8'))
    if len(m)!=1: raise RuntimeError('bare ROM image packer changed')
    asm=work/'rom-assembly'; asm.mkdir(exist_ok=True); rom=work/'cpu.rom'
    script='set -euo pipefail\nSRC="$1"\nTMP="$2"\n'+m[0]+'\nimage 0x08000000 131072 "$3"\n'
    env=dict(graphics.COMMAND_ENV)
    for k in ('SDKROOT','CFLAGS','CXXFLAGS','LDFLAGS','IPHONEOS_DEPLOYMENT_TARGET'): env.pop(k,None)
    core=graphics.command(['brew','--prefix','coreutils'],timeout=30)[1].strip(); env['PATH']=str(Path(core)/'libexec/gnubin')+os.pathsep+env['PATH']
    graphics.command(['bash','-c',script,'cpu-rom-packer',fixture,asm,rom],timeout=30,env=env)
    if not rom.is_file() or rom.stat().st_size!=131072: raise RuntimeError('CPU ROM size mismatch')
    return rom

def build_app(lib,rom,engine,work):
    sdk=engine['toolchain']['sdk_path']; clang=graphics.command(['xcrun','--sdk','iphonesimulator','-f','clang'],timeout=30)[1].strip(); app=work/'CPUHost.app'; (app/'Frameworks').mkdir(parents=True,exist_ok=True); emb=app/'Frameworks/libFirmwareFrameProbe.dylib'; shutil.copyfile(lib,emb); shutil.copyfile(rom,app/'cpu.rom'); binary=app/'CPUHost'; src=ROOT/'tests/firmware-cpu-host.m'
    args=[clang,'-target','arm64-apple-ios27.0-simulator','-isysroot',sdk,'-O2','-fobjc-arc','-fmodules','-Wall','-Wextra','-Werror=incompatible-pointer-types','-I',Path(engine['source_dir'])/'contrib/ios-app',src,emb,'-Wl,-rpath,@executable_path/Frameworks','-framework','UIKit','-framework','Foundation','-o',binary]; graphics.command(args,timeout=180)
    info={'CFBundleDevelopmentRegion':'en','CFBundleExecutable':binary.name,'CFBundleIdentifier':BUNDLE,'CFBundleName':'CPUHost','CFBundlePackageType':'APPL','CFBundleVersion':'1','CFBundleShortVersionString':'1.0','MinimumOSVersion':'27.0','LSRequiresIPhoneOS':True,'UIDeviceFamily':[1],'DTPlatformName':'iphonesimulator','DTSDKName':'iphonesimulator'+engine['toolchain']['sdk_version'],'CFBundleSupportedPlatforms':['iPhoneSimulator'],'UISupportedInterfaceOrientations':['UIInterfaceOrientationPortrait'],'UIApplicationSceneManifest':{'UIApplicationSupportsMultipleScenes':False,'UISceneConfigurations':{'UIWindowSceneSessionRoleApplication':[{'UISceneConfigurationName':'CPUHost','UISceneDelegateClassName':'CPUSceneDelegate'}]}}}
    with (app/'Info.plist').open('wb') as f: plistlib.dump(info,f,fmt=plistlib.FMT_BINARY)
    graphics.command(['codesign','--force','--sign','-',emb],timeout=30); graphics.command(['codesign','--force','--sign','-',app],timeout=60); graphics.command(['codesign','--verify','--deep','--strict',app],timeout=30); return app,binary

def run_app(app,runtime,device,work,evidence,report):
    udid=graphics.command(['xcrun','simctl','create','OldNewiOS CPU semantic probe',device['identifier'],runtime['identifier']],timeout=60)[1].strip(); uuid.UUID(udid); report['simulator']={'udid':udid,'runtime':runtime['identifier'],'device_type':device['name']}; docs=None
    cleanup_errors=[]
    try:
        graphics.command(['xcrun','simctl','boot',udid],timeout=90); graphics.wait_until_responsive(udid,evidence,report); graphics.command(['xcrun','simctl','install',udid,app],timeout=120); docs=Path(graphics.command(['xcrun','simctl','get_app_container',udid,BUNDLE,'data'],timeout=30)[1].strip())/'Documents'; graphics.command(['xcrun','simctl','launch','--terminate-running-process',udid,BUNDLE],timeout=60)
        deadline=time.monotonic()+240; state=None
        while time.monotonic()<deadline:
            p=docs/'cpu-host-state.json'
            if p.is_file(): state=json.loads(p.read_text(encoding='utf-8'))
            if state and state.get('phase') in ('completed','failed'): break
            time.sleep(.2)
        validate_completion(state)
        report.update(result='pass',guest_code_executed=True,ios27_application_tested=True,actual_cpu_tested=True,host_completion=state)
    finally:
        if docs:
            for n in ('cpu-host-state.json','cpu-host.log'):
                p=docs/n
                if p.is_file():
                    try: shutil.copyfile(p,evidence/n)
                    except Exception as e: cleanup_errors.append({'operation':'preserve-'+n,'error':str(e)})
        for a in (['xcrun','simctl','terminate',udid,BUNDLE],['xcrun','simctl','shutdown',udid],['xcrun','simctl','delete',udid]):
            try: graphics.command(a,timeout=30,check=False)
            except Exception as e: cleanup_errors.append({'operation':a[-1],'error':str(e)})
        if cleanup_errors: report['cleanup_errors']=cleanup_errors

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--engine-report',required=True,type=Path); ap.add_argument('--work',type=Path,default=Path('build/firmware-simulator-cpu')); a=ap.parse_args()
    if platform.system()!='Darwin' or platform.machine().lower() not in ('arm64','aarch64'): raise SystemExit('Xcode27 Apple arm64 host required')
    work=a.work.resolve(); evidence=work/'evidence'; evidence.mkdir(parents=True,exist_ok=True); report={'result':'not-run','physical_device':False,'apple_firmware_executed':False,'guest_boot_tested':False,'guest_code_executed':False,'ios27_application_tested':False,'actual_cpu_tested':False,'backend':'tcti','expected_semihost':EXPECTED.decode(),'scope':'authored ARM CPU semantic checks in existing iOS27 TCTI engine'}
    try:
        graphics.select_toolchain(evidence); er,lib=load_engine(a.engine_report); report['engine_report_sha256']=sha(a.engine_report); report['engine_library_sha256']=sha(lib); report['engine_identity']={'recipe_key':er.get('recipe_key'),'library':er.get('library')}; fixture=derive(work,evidence); report['fixture']=json.loads((evidence/'cpu-fixture.json').read_text(encoding='utf-8')); rom=compile_rom(er['source_dir'],fixture,work,evidence); report['rom_sha256']=sha(rom); app,binary=build_app(lib,rom,er,work); report['app']={'binary_sha256':sha(binary),'engine_sha256':sha(app/'Frameworks/libFirmwareFrameProbe.dylib'),'source_engine_sha256':sha(lib),'host_source_sha256':sha(ROOT/'tests/firmware-cpu-host.m'),'bundle_identifier':BUNDLE,'rom_sha256':sha(app/'cpu.rom')}; runtime,device=graphics.available_simulator(evidence); run_app(app,runtime,device,work,evidence,report)
    except BaseException as e: report['result']='fail'; report['error']=type(e).__name__+': '+str(e); raise
    finally: save(evidence/'simulator-cpu-check.json',report)
    print(json.dumps(report,indent=2))
if __name__=='__main__': main()
