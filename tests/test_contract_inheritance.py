"""Receiver ancestry and overrides must survive batch-inventory grouping."""
import importlib.util
from pathlib import Path
import unittest
import tempfile

spec=importlib.util.spec_from_file_location('contract_scan',Path(__file__).parents[1]/'scripts/scan_cached_framework_contracts.py')
scan=importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)

def cls(parent,instance=(),class_methods=(),constant=()):
    return {'superclass':parent,'-':set(instance),'+':set(class_methods),'constant_body':set(constant)}

class InheritedContracts(unittest.TestCase):
    def test_soft_linked_class_strings_use_objc_exports_instead_of_c_symbol_prefixes(self):
        result=scan.dynamic_class_contracts({'SSVMutablePlayActivityEvent','existing','ordinary UI text'},
            {'_OBJC_CLASS_$_SSVMutablePlayActivityEvent','_OBJC_CLASS_$_existing','_ordinary UI text'}, {'existing'})
        self.assertEqual([item['name'] for item in result],['SSVMutablePlayActivityEvent'])

    def test_same_selector_on_unrelated_class_does_not_supply_receiver(self):
        host={'UIView':cls(None,('layoutSubviews',),constant=('-layoutSubviews',)),
              'OtherView':cls(None,('floating',))}
        guests={'Header':cls('UIView')}
        result=scan.inherited_host_contracts(host,guests,{'floating','layoutSubviews'})
        self.assertEqual([(r['provider'],r['selector'],r['inventory'])for r in result],
                         [('UIView','layoutSubviews','constant_body')])
        self.assertEqual(scan.receiver_contract({**host,**guests},'Header','-','floating'),'not_declared')

    def test_guest_override_masks_host_body_and_descendants_are_grouped(self):
        host={'Base':cls(None,('layoutSubviews','sizeThatFits:'),('factory',),('-layoutSubviews',))}
        guests={'A':cls('Base',('layoutSubviews',)), 'B':cls('A'), 'C':cls('Base')}
        result=scan.inherited_host_contracts(host,guests,{'layoutSubviews','sizeThatFits:','factory'})
        by_key={(r['kind'],r['selector']):r for r in result}
        self.assertEqual(by_key[('-','layoutSubviews')]['receivers'],['C'])
        self.assertEqual(by_key[('-','sizeThatFits:')]['receivers'],['A','B','C'])
        self.assertEqual(by_key[('+','factory')]['receivers'],['A','B','C'])

    def test_cycles_and_unknown_ancestors_do_not_invent_providers(self):
        guests={'A':cls('B'),'B':cls('A'),'C':cls('Unknown')}
        self.assertEqual(scan.inherited_host_contracts({},guests,{'floating'}),[])

    def test_real_metaclass_warning_is_included_in_historical_batch(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'trace.log'
            path.write_text('Warning: Class 0x3805f3d0 (metaclass "MPMediaQuery", 0x3805f3c0) does not respond to selector "setFilteringDisabled:"! Returning 0.\n',encoding='utf-8')
            result=scan.compare_traces([path],{'MPMediaQuery':cls(None)},set())
            self.assertEqual(result['observed_misses']['+[MPMediaQuery setFilteringDisabled:]']['current_inventory'],'not_declared')

if __name__=='__main__':unittest.main()
