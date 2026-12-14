"""Table transactions, cell ownership and escaping UIKit blocks."""


def apply(root, replace_once):
    view = root / 'src/frameworks/uikit/ui_view.rs'
    table = view.with_suffix('') / 'ui_table_view.rs'
    replace_once(table, '    auto_reloaded: bool,', '''    auto_reloaded: bool,
    updates: oldnewios_updates::Updates,''')
    replace_once(table, '            auto_reloaded: false,', '''            auto_reloaded: false,
            updates: Default::default(),''')
    replace_once(table, 'pub struct UITableViewHostObject {',
                 'mod oldnewios_updates;\n\npub struct UITableViewHostObject {')
    replace_once(table, '- (id)selectedBackgroundView { nil }', '''- (id)selectedBackgroundView { nil }
- (id)_tableView {
    let table: id = msg_class![env; UITableView class];
    let mut parent: id = msg![env; this superview];
    while parent != nil {
        if msg![env; parent isKindOfClass:table] { return parent; }
        parent = msg![env; parent superview];
    }
    nil
}
- (id)selectionTintColor { msg![env; this tintColor] }''')
    replace_once(table, '- (())reloadData {', '''- (())reloadData {
    if oldnewios_updates::defer_reload(env, this) { return; }''')
    replace_once(table, '    clear_cells(env, this, false);', '''    oldnewios_updates::cancel(env, this);
    clear_cells(env, this, false);''')
    replace_once(table, '''- (())beginUpdates {}
- (())endUpdates {}''', '''- (())beginUpdates { oldnewios_updates::begin(env, this); }
- (())endUpdates { oldnewios_updates::end(env, this); }
- (())performBatchUpdates:(id)updates completion:(id)completion {
    oldnewios_updates::perform(env, this, updates, completion);
}
- (())_performBatchUpdates:(id)updates completion:(id)completion {
    oldnewios_updates::perform(env, this, updates, completion);
}
- (())_performBatchUpdates:(id)updates withContext:(id)_context completion:(id)completion {
    oldnewios_updates::perform(env, this, updates, completion);
}
- (())insertSections:(id)_sections withRowAnimation:(i32)_animation { () = msg![env; this reloadData]; }
- (())deleteSections:(id)_sections withRowAnimation:(i32)_animation { () = msg![env; this reloadData]; }
- (())moveSection:(i32)_source toSection:(i32)_destination { () = msg![env; this reloadData]; }
- (())moveRowAtIndexPath:(id)_source toIndexPath:(id)_destination { () = msg![env; this reloadData]; }''')

    text = view.read_text(encoding='utf-8')
    start = text.index('    // 2. Fire `completion(BOOL finished)`')
    end = text.index('    let context_num: id = msg_class![env; NSNumber numberWithUnsignedInt:bits];', start)
    replace_once(view, text[start:end], '''    if completion.is_null() { return; }
    let total_delay = (delay + duration).max(0.0);
    // A timer outlives the caller's frame. Store the promoted pointer, not
    // the original stack address, which may already be reused at fire time.
    let bits = crate::libc::blocks::copy(env, completion.cast_const().cast()).to_bits();
''')
    replace_once(view, '''        // Pair the retain we issued in `animateWithDuration:...`.
        let block_id: id = block.cast();
        release(env, block_id);''',
                 '''        crate::libc::blocks::release_block(env, block.cast_const().cast());''')
