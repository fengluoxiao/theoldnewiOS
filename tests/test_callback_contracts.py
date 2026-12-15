"""Reject the old collection batch stub without requiring an application run."""
import importlib.util
from pathlib import Path
import unittest
import tempfile
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('callbacks', Path(__file__).parents[1] / 'scripts/check_callback_contracts.py')
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)


class CallbackContracts(unittest.TestCase):
    def method(self, body):
        text = '@implementation UICollectionView:UIView\n- (())performBatchUpdates:(id)_updates completion:(id)_completion {\n' + body + '\n}\n@end'
        return next(scan.methods(text))

    def test_refresh_does_not_execute_the_supplied_blocks(self):
        method = self.method('() = msg![env; this reloadData];')
        self.assertEqual(method['discarded_callbacks'], ['_updates', '_completion'])

    def test_delegation_is_unverified_rather_than_an_execution_pass(self):
        method = self.method('updates::perform(env, this, _updates, _completion);')
        self.assertEqual(method['discarded_callbacks'], [])
        self.assertEqual(method['status'], 'argument_used_execution_unverified')

    def test_comments_strings_and_diagnostic_calls_are_not_consumption(self):
        method = self.method('/* _updates /* nested */ */\nlog!("{} _updates {", _completion);\nprintln!("{}", _updates);\nlet label = r###"_updates } \""###;')
        self.assertEqual(method['discarded_callbacks'], ['_updates', '_completion'])

    def test_balanced_bodies_do_not_consume_the_next_method(self):
        text = '@implementation A:NSObject\n- (())setFrame:(CGRect)_frame {}\n- (id)init { nil }\n- (())run:(id)block { if true { blocks::invoke(env, block); } }\n@end'
        methods = list(scan.methods(text))
        self.assertEqual([m['selector'] for m in methods], ['setFrame:', 'init', 'run:'])
        self.assertTrue(methods[0]['empty_setter'])
        self.assertTrue(methods[1]['null_initializer'])
        self.assertFalse(methods[2]['discarded_callbacks'])

    def test_multiline_nested_types_and_lifetimes(self):
        text = "@implementation A:NSObject\n+ (())run:(MutPtr<()>)block\n completion:(id)handler { let _: &'static str = \"} @end\"; helper(env, block, handler); }\n@end"
        method = next(scan.methods(text))
        self.assertEqual(method['selector'], 'run:completion:')
        self.assertEqual(method['callback_arguments'], ['block', 'handler'])
        self.assertFalse(method['discarded_callbacks'])

    def test_critical_property_setter_cannot_only_log_its_value(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'src').mkdir()
            (root / 'src/fixture.rs').write_text('@implementation A:NSObject\n- (())setField:(id)value {println!("{:?}",value);}\n@end', encoding='utf-8')
            with patch.object(scan, 'CRITICAL', {('A', '-', 'setField:')}):
                report = scan.audit(root)
            self.assertEqual(report['critical_failures'][0]['status'], 'empty_implementation')


if __name__ == '__main__':
    unittest.main()
