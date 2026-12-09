"""Expose the standard UIViewController rotation callbacks to runtime lookup."""


def apply(root, replace_once):
    replace_once(root / 'src/frameworks/uikit/ui_view_controller.rs',
                 '- (bool)shouldAutorotate {', '''// UIKit's base rotation notifications do nothing. Their Method/IMP
// entries must still exist for subclasses and ordinary runtime replacement.
- (())willRotateToInterfaceOrientation:(UIInterfaceOrientation)_orientation duration:(f64)_duration { }
- (())willAnimateRotationToInterfaceOrientation:(UIInterfaceOrientation)_orientation duration:(f64)_duration { }
- (())didRotateFromInterfaceOrientation:(UIInterfaceOrientation)_orientation { }

- (bool)shouldAutorotate {''')
