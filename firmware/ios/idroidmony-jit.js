// Bundled StikDebug script for OldNewiOS.
//
// iDroidmony's engine asks for its JIT region with the legacy brk #0x69 trap.
// The patched AArch64 QEMU backend uses StikJIT's universal x16=1/0 brk #0xf00d
// protocol. This script handles both. For addresses above the 9-hex-digit range
// accepted by StikDebug's bulk helper, it blesses every 16 KiB page directly so
// the full address is preserved.
(function () {
    const PAGE = 16384;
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
        if (!size) return;
        if (at + size <= BULK_ADDRESS_LIMIT) {
            const response = prepare_memory_region(Number(at), Number(size));
            if (response === 'OK') return;
            log('OldNewiOS: prepare_memory_region: ' + response);
        }
        for (let page = at; page < at + size; page += BigInt(PAGE)) {
            const response = send_command('M' + page.toString(16) + ',1:69');
            if (response !== 'OK') {
                throw new Error('page 0x' + page.toString(16) + ': ' + response);
            }
        }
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
                const started = Date.now();
                prepare(at, size);
                log('OldNewiOS: prepared in ' + (Date.now() - started) +
                    ' ms, last page: ' +
                    send_command('m' + (at + size - BigInt(PAGE)).toString(16) + ',1'));
                log('OldNewiOS: skip brk: ' +
                    send_command('P20=' + little(pc + 4n) + ';thread:' + tid + ';'));
                break;
            }

            if (immediate === 0xf00dn) {
                if (!registers['10']) {
                    log('OldNewiOS: missing x16 for brk #0xf00d');
                    break;
                }
                const command = number(registers['10']);
                const pcResponse = send_command(
                    'P20=' + little(pc + 4n) + ';thread:' + tid + ';');
                if (command === 0n) {
                    log('OldNewiOS: detach: ' + send_command('D'));
                    attached = false;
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
                let at = number(registers['00']);
                const size = number(registers['01']);
                if (at === 0n) {
                    const allocated = send_command('_M' + size.toString(16) + ',rx');
                    if (!/^[0-9a-f]+$/i.test(allocated || '')) {
                        throw new Error('OldNewiOS: RX allocation failed: ' + allocated);
                    }
                    at = BigInt('0x' + allocated);
                    log('OldNewiOS: allocated 0x' + at.toString(16));
                }
                log('OldNewiOS: universal ' + (size >> 20n) +
                    ' MB at 0x' + at.toString(16));
                const started = Date.now();
                prepare(at, size);
                log('OldNewiOS: universal prepared in ' + (Date.now() - started) +
                    ' ms, pc: ' + pcResponse);
                log('OldNewiOS: x0: ' +
                    send_command('P0=' + little(at) + ';thread:' + tid + ';'));
                continue;
            }

            log('OldNewiOS: not our breakpoint: ' + immediate.toString(16) +
                ', pc 0x' + pc.toString(16));
            break;
        }
    } finally {
        if (attached) log('OldNewiOS: detached: ' + send_command('D'));
    }
})();
