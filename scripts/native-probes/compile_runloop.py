"""Include only the CF lifecycle probe in the SDK check's generated tree.

No probe is executed or included in the separate shipping-device build.
"""
from pathlib import Path
root = Path(__file__).resolve().parents[2]
target = root/'build/runtime/src/frameworks/core_foundation/cf_run_loop/oldnewios_driver.rs'
source = target.read_text(encoding='utf-8')
assert 'fn ci_runloop_lifecycle' not in source
target.write_text(source+'\n'+(Path(__file__).parent/'runloop_lifecycle_probe.rs').read_text(encoding='utf-8'),
                  encoding='utf-8', newline='\n')
print('Added the CF lifecycle probe for SDK compilation only; no runtime result claimed.')
