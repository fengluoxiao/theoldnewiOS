"""Legacy scene records use NSValue's historical CGRect spelling."""
def apply(root,replace_once):
    replace_once(root/'src/frameworks/foundation/ns_value.rs',
        '- (CGRect)CGRectValue {',
        '- (CGRect)CGRect {msg![env;this CGRectValue]}\n\n- (CGRect)CGRectValue {')
