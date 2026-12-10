// Independent UIKit state/ordering oracle, not animation frame-rate evidence.
#import <UIKit/UIKit.h>
uint32_t oldnewios_ci_animation_scope(void) {
    BOOL initial = UIView.areAnimationsEnabled;
    __block uint32_t result = 0;
    [UIView setAnimationsEnabled:YES];
    if (UIView.areAnimationsEnabled) result |= 1;
    [UIView performWithoutAnimation:^{
        if (!UIView.areAnimationsEnabled) result |= 2;
        [UIView performWithoutAnimation:^{ if (!UIView.areAnimationsEnabled) result |= 4; }];
        if (!UIView.areAnimationsEnabled) result |= 8;
        [UIView setAnimationsEnabled:YES];
    }];
    if (UIView.areAnimationsEnabled) result |= 16;
    [UIView setAnimationsEnabled:NO];
    [UIView performWithoutAnimation:^{ if (!UIView.areAnimationsEnabled) result |= 32; }];
    if (!UIView.areAnimationsEnabled) result |= 64;
    [UIView setAnimationsEnabled:initial];
    return result;
}
