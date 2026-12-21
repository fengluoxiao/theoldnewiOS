"""Prepare and run independent native TCTI contract probes.

The module intentionally has no dependency on firmware/build.py or the phone
preparer. Its preparation API is usable by a CPU-only build job; the run API is
restricted to an Apple AArch64 Xcode host and executes host gadgets only.
"""
from pathlib import Path
import platform
import subprocess


def prepare_tcti_native_contracts(source, root, work):
    """Extract actual generated call/scalar/memory/frame bodies; do not execute them."""
    source, root, work = Path(source), Path(root), Path(work)
    from tcti_call_contract import prepare as prepare_call
    from tcti_scalar_contract import prepare as prepare_scalar
    from tcti_memory_contract import prepare as prepare_memory
    from tcti_frame_contract import prepare as prepare_frame
    from tcti_address_contract import prepare as prepare_address
    from tcti_selector_contract import prepare as prepare_selector

    call_contract = prepare_call(source, work / 'tcti-call-contract')
    scalar_include, scalar_contract = prepare_scalar(source, work)
    memory_include, memory_contract = prepare_memory(source, work)
    address_include, address_contract = prepare_address(source, work)
    selector_include, selector_contract = prepare_selector(source, work)
    frame_include = prepare_frame(source, work)
    frame_contract = {
        'base': 'start-of-allocation',
        'bytes': 'TCG_STATIC_CALL_ARGS_SIZE + TCG_STATIC_FRAME_SIZE',
        'alignment': 16,
        'offsets': 'QEMU 11 positive offsets',
        'actual_allocator_contract': True,
        'sanitizers': ['address', 'undefined'],
        'guest_boot_tested': False,
    }
    return {
        'call': (call_contract, work / 'tcti-call-check'),
        'scalar': (scalar_include, scalar_contract, work / 'tcti-scalar-check'),
        'memory': (memory_include, memory_contract, work / 'tcti-memory-check'),
        'address': (address_include, address_contract, work / 'tcti-address-check'),
        'selector': (selector_include, selector_contract, work / 'tcti-selector-check'),
        'frame': (frame_include, frame_contract, work / 'tcti-frame-check'),
    }


def _run(command, env):
    subprocess.run([str(item) for item in command], env=env, check=True)


def run_tcti_native_contracts(source, root, work, env):
    """Compile and execute extracted production gadgets on Xcode macOS arm64."""
    source, root, work = Path(source), Path(root), Path(work)
    if platform.system() != 'Darwin' or platform.machine().lower() not in ('arm64', 'aarch64'):
        raise RuntimeError('TCTI native contracts require an Apple AArch64 Xcode host')
    # Reuse the runner from either the iOS build or CPU-only workflow without
    # accidentally targeting the device SDK for a host executable.
    env = dict(env)
    for key in ('SDKROOT', 'IPHONEOS_DEPLOYMENT_TARGET', 'MACOSX_DEPLOYMENT_TARGET'):
        env.pop(key, None)
    env['UBSAN_OPTIONS'] = 'halt_on_error=1:print_stacktrace=1'
    prepared = prepare_tcti_native_contracts(source, root, work)
    call, call_binary = prepared['call']
    _run(['xcrun', '--sdk', 'macosx', 'clang', '-arch', 'arm64', '-std=gnu11',
          '-Wall', '-Wextra', '-Werror', '-O2', '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined',
          '-DTCTI_CALL_GADGET_INCLUDE="' + str(call['native_test_include']) + '"',
          root / 'tests/firmware-tcti-call.c', '-o', call_binary], env)
    _run([call_binary], env)
    call_receipt = {
        'registers': call['registers'],
        'qemu_max_helper_args': call['qemu_max_helper_args'],
        'qemu_build_bug_gate': call['qemu_build_bug_gate'],
        'i128_argument_abi': call['i128_argument_abi'],
        'i128_return_abi': call['i128_return_abi'],
        'i128_high_return_register': call['i128_high_return_register'],
        'host_native_probe': 'passed',
        'test_cases': ['7 logical scalar helper arguments',
                       '7 logical arguments occupying x0-x7 via i128 input',
                       'i128 return in x0/x1'],
        'xcode_host_arch': 'arm64',
        'sanitizers': ['address', 'undefined'],
        'saved_state_checks': ['x14', 'x15', 'stream continuation', '16-byte stack alignment'],
        'guest_code_executed': False,
    }

    scalar_include, scalar, scalar_binary = prepared['scalar']
    _run(['xcrun', '--sdk', 'macosx', 'clang', '-arch', 'arm64', '-std=gnu11',
          '-Wall', '-Wextra', '-Werror', '-O2', '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined',
          '-DTCTI_SCALAR_GENERATED="' + str(scalar_include) + '"',
          root / 'tests/firmware-tcti-scalar.c', '-o', scalar_binary], env)
    _run([scalar_binary], env)
    scalar_receipt = dict(scalar, host_native_probe='passed',
                          semantic_oracle='independent C reference arithmetic',
                          address_undefined_sanitizers=True,
                          guest_code_executed=False)

    memory_include, memory, memory_binary = prepared['memory']
    _run(['xcrun', '--sdk', 'macosx', 'clang', '-arch', 'arm64', '-std=gnu11',
          '-Wall', '-Wextra', '-Werror', '-O2', '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined',
          '-DTCTI_MEMORY_GENERATED="' + str(memory_include) + '"',
          root / 'tests/firmware-tcti-memory.c', '-o', memory_binary], env)
    _run([memory_binary], env)
    memory_receipt = dict(memory, host_native_probe='passed',
                          address_undefined_sanitizers=True,
                          guest_code_executed=False)

    address_include, address, address_binary = prepared['address']
    _run(['xcrun', '--sdk', 'macosx', 'clang', '-arch', 'arm64', '-std=c11',
          '-Wall', '-Wextra', '-Werror', '-O2', '-fsanitize=address,undefined',
          '-fno-sanitize-recover=undefined',
          '-DTCTI_ADDRESS_GENERATED="' + str(address_include) + '"',
          root / 'tests/firmware-tcti-address.c', '-o', address_binary], env)
    _run([address_binary], env)
    address_receipt = dict(address, host_native_probe='passed',
                           address_undefined_sanitizers=True,
                           guest_code_executed=False)

    selector_include, selector, selector_binary = prepared['selector']
    selector_command = ['xcrun', '--sdk', 'macosx', 'clang', '-arch', 'arm64',
                        '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-O2',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined',
                        '-DTCTI_SELECTOR_GENERATED="' + str(selector_include) + '"',
                        root / 'tests/firmware-tcti-selector.c']
    negative_binary = work / 'tcti-selector-before-check'
    _run(selector_command + ['-DTCTI_SELECTOR_NEGATIVE_CONTROL=1',
                             '-o', negative_binary], env)
    negative = subprocess.run([str(negative_binary)], env=env)
    if negative.returncode != 2:
        raise RuntimeError('Pre-fix memory selector negative control must reject with exit 2; got '
                           + str(negative.returncode))
    print('TCTI pre-fix memory selector negative control: rejected with exit 2.', flush=True)
    _run(selector_command + ['-o', selector_binary], env)
    _run([selector_binary], env)
    selector_receipt = dict(selector, host_native_probe='passed',
                            pre_fix_negative_control='rejected',
                            pre_fix_negative_control_exit=negative.returncode,
                            address_undefined_sanitizers=True,
                            guest_code_executed=False)

    frame_include, frame, frame_binary = prepared['frame']
    _run(['xcrun', '--sdk', 'macosx', 'clang', '-arch', 'arm64', '-std=c11',
          '-Wall', '-Wextra', '-Werror', '-O2', '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined',
          '-DTCTI_FRAME_CONTRACT="' + str(frame_include) + '"',
          root / 'tests/firmware-tcti-frame.c', '-o', frame_binary], env)
    _run([frame_binary], env)
    frame_receipt = dict(frame)
    return {'call': call_receipt, 'scalar': scalar_receipt,
            'memory': memory_receipt, 'address': address_receipt,
            'selector': selector_receipt,
            'frame': frame_receipt}


if __name__ == '__main__':
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, help='patched QEMU source tree')
    parser.add_argument('--root', required=True, help='theoldnewiOS source tree')
    parser.add_argument('--work', required=True, help='native contract workspace')
    parser.add_argument('--prepare-only', action='store_true',
                        help='extract contracts without executing native probes')
    options = parser.parse_args()
    if options.prepare_only:
        prepared = prepare_tcti_native_contracts(options.source, options.root, options.work)
        print(json.dumps({key: 'prepared' for key in prepared}, sort_keys=True))
    else:
        import os
        reports = run_tcti_native_contracts(options.source, options.root,
                                            options.work, dict(os.environ))
        print(json.dumps(reports, indent=2, sort_keys=True))
