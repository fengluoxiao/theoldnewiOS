// Bundled StikDebug script for OldNewiOS.
//
// iDroidmony's engine asks for its JIT region with the legacy brk #0x69 trap.
// The patched AArch64 QEMU backend uses StikJIT's universal x16=1/0 brk #0xf00d
// protocol. This script handles both and uses StikDebug's native bulk helper;
// addresses outside its 9-hex-digit range are declined immediately so the
// engine can fail fast instead of leaving the target stopped for minutes.
(function () {
    const BULK_ADDRESS_LIMIT = 0x1000000000n;

    function fields(stop) {
        const result = {};
        stop.slice(3).split(';').forEach(function (word) {
            const separator = word.indexOf(':');
            if (separator > 0 && !(word.slice(0, separator) in result)) {
                result[word.slice(0, separator)] = word.slice(separator + 1);
            }
        });
        return result;
    }

    function number(hex) {
        return BigInt('0x' + hex.match(/../g).reverse().join(''));
    }

    function little(value) {
        let result = '';
        for (let index = 0; index < 8; index++) {
            result += Number(value & 0xffn).toString(16).padStart(2, '0');
            value >>= 8n;
        }
        return result;
    }

    function prepare(at, size) {
        if (!size) return 'OK';
        if (at + size > BULK_ADDRESS_LIMIT) return 'above-9-hex-limit';
        return prepare_memory_region(Number(at), Number(size));
    }

    function skipBreakpoint(pc, tid) {
        const response = send_command(
            'P20=' + little(pc + 4n) + ';thread:' + tid + ';');
        if (!/^OK$/i.test(response || '')) {
            throw new Error('OldNewiOS: could not skip breakpoint: ' + response);
        }
        return response;
    }

    function detach() {
        const response = send_command('D');
        log('OldNewiOS: detach response: ' + response);
        if (!/^OK$/i.test(response || '')) {
            throw new Error('OldNewiOS: debugger detach was not confirmed: ' + response);
        }
        attached = false;
        return response;
    }

    const pid = get_pid();
    const attach = send_command('vAttach;' + pid.toString(16));
    log('OldNewiOS: attach_response = ' + String(attach).slice(0, 40));
    if (!/^(OK|[ST][0-9a-f]{2})/i.test(attach || '')) {
        throw new Error('OldNewiOS: debugger did not attach: ' + attach);
    }

    let next = 'c';
    let attached = true;
    try {
        for (;;) {
            const stop = send_command(next);
            next = 'c';
            if (/^[WX]/.test(stop || '')) {
                attached = false;
                log('OldNewiOS: target ended: ' + stop.slice(0, 40));
                return;
            }
            if (!/^T/.test(stop || '')) {
                log('OldNewiOS: unexpected stop reply: ' + stop);
                break;
            }

            const registers = fields(stop);
            const tid = registers.thread;
            const kind = parseInt(registers.metype || '0', 16);
            if (!tid || !registers['20']) {
                log('OldNewiOS: missing thread/PC: ' + stop.slice(0, 80));
                break;
            }
            const pc = number(registers['20']);

            if (kind === 5) {
                const signal = stop.slice(1, 3);
                if (signal === '11' || signal === '13') continue;
                log('OldNewiOS: forwarding signal 0x' + signal);
                next = 'vCont;S' + signal + ':' + tid + ';c';
                continue;
            }

            const word = send_command('m' + pc.toString(16) + ',4');
            if (!/^[0-9a-f]{8}$/i.test(word || '')) {
                log('OldNewiOS: could not read instruction at 0x' + pc.toString(16));
                break;
            }
            const instruction = number(word);
            const immediate = (instruction >> 5n) & 0xffffn;

            if (immediate === 0x69n) {
                if (!registers['00'] || !registers['01']) {
                    log('OldNewiOS: missing x0/x1 for brk #0x69');
                    break;
                }
                const at = number(registers['00']);
                const size = number(registers['01']);
                log('OldNewiOS: ' + (size >> 20n) + ' MB at 0x' + at.toString(16));
                const response = prepare(at, size);
                log('OldNewiOS: legacy prepare: ' + response);
                log('OldNewiOS: skip brk: ' + skipBreakpoint(pc, tid));
                if (response === 'OK') {
                    log('OldNewiOS: detached: ' + detach());
                    return;
                }
                log('OldNewiOS: legacy declined: ' +
                    send_command('P0=' + little(0n) + ';thread:' + tid + ';'));
                continue;
            }

            if (immediate === 0xf00dn) {
                if (!registers['10']) {
                    log('OldNewiOS: missing x16 for brk #0xf00d');
                    break;
                }
                const command = number(registers['10']);
                const pcResponse = skipBreakpoint(pc, tid);
                if (command === 0n) {
                    log('OldNewiOS: detach: ' + detach());
                    return;
                }
                if (command !== 1n) {
                    log('OldNewiOS: unsupported universal command ' + command);
                    break;
                }
                if (!registers['00'] || !registers['01']) {
                    log('OldNewiOS: missing x0/x1 for brk #0xf00d');
                    break;
                }
                const at = number(registers['00']);
                const size = number(registers['01']);
                if (at === 0n) {
                    log('OldNewiOS: universal allocation declined; using the low engine region');
                    log('OldNewiOS: x0: ' +
                        send_command('P0=' + little(0n) + ';thread:' + tid + ';'));
                    continue;
                }
                log('OldNewiOS: universal ' + (size >> 20n) +
                    ' MB at 0x' + at.toString(16));
                const response = prepare(at, size);
                log('OldNewiOS: universal prepare: ' + response +
                    ', pc: ' + pcResponse);
                log('OldNewiOS: x0: ' +
                    send_command('P0=' + little(response === 'OK' ? at : 0n) +
                        ';thread:' + tid + ';'));
                continue;
            }

            log('OldNewiOS: not our breakpoint: ' + immediate.toString(16) +
                ', pc 0x' + pc.toString(16));
            break;
        }
    } finally {
        if (attached) {
            try {
                log('OldNewiOS: detached: ' + detach());
            } catch (error) {
                log('OldNewiOS: detach retry failed: ' + error.message);
            }
        }
    }
})();
