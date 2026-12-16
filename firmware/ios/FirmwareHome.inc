// GPL-2.0-or-later. Native host library, separate from the original guest UI.
@interface FirmwareBackground : UIView
@property(nonatomic) CAGradientLayer *gradient;
@end
@implementation FirmwareBackground
- (instancetype)initWithFrame:(CGRect)frame {
    if ((self = [super initWithFrame:frame])) {
        self.backgroundColor = UIColor.systemGroupedBackgroundColor;
        _gradient = [CAGradientLayer layer];
        _gradient.colors = @[(id)[UIColor.systemBlueColor colorWithAlphaComponent:0.13].CGColor,
            (id)UIColor.clearColor.CGColor, (id)[UIColor.systemIndigoColor colorWithAlphaComponent:0.08].CGColor];
        _gradient.startPoint = CGPointZero; _gradient.endPoint = CGPointMake(1, 1);
        [self.layer addSublayer:_gradient];
    }
    return self;
}
- (void)layoutSubviews { [super layoutSubviews]; self.gradient.frame = self.bounds; }
@end

static UILabel *FirmwareHeading(NSString *text) {
    UILabel *label = [UILabel new]; label.text = text;
    label.font = [UIFont preferredFontForTextStyle:UIFontTextStyleTitle2];
    label.adjustsFontForContentSizeCategory = YES; label.numberOfLines = 0;
    return label;
}
static UIControl *FirmwareCard(NSString *title, NSString *detail, NSString *symbol, UIColor *tint, void (^action)(void)) {
    UIControl *card = [UIControl new];
    card.layer.cornerRadius = 26; card.layer.cornerCurve = kCACornerCurveContinuous; card.clipsToBounds = YES;
    UIVisualEffectView *material = [[UIVisualEffectView alloc] initWithEffect:[UIBlurEffect effectWithStyle:UIBlurEffectStyleSystemThinMaterial]];
    material.userInteractionEnabled = NO; material.translatesAutoresizingMaskIntoConstraints = NO; [card addSubview:material];
    UIImageView *icon = [[UIImageView alloc] initWithImage:[UIImage systemImageNamed:symbol
        withConfiguration:[UIImageSymbolConfiguration configurationWithPointSize:30 weight:UIImageSymbolWeightMedium]]];
    icon.tintColor = tint; icon.contentMode = UIViewContentModeCenter; icon.backgroundColor = [tint colorWithAlphaComponent:0.12];
    icon.layer.cornerRadius = 18; icon.clipsToBounds = YES;
    [icon.widthAnchor constraintEqualToConstant:68].active = YES;
    [icon.heightAnchor constraintEqualToConstant:68].active = YES;
    UILabel *name = [UILabel new]; name.text = title; name.font = [UIFont preferredFontForTextStyle:UIFontTextStyleHeadline]; name.numberOfLines = 0;
    UILabel *subtitle = [UILabel new]; subtitle.text = detail; subtitle.font = [UIFont preferredFontForTextStyle:UIFontTextStyleSubheadline];
    subtitle.textColor = UIColor.secondaryLabelColor; subtitle.numberOfLines = 0;
    UIStackView *text = [[UIStackView alloc] initWithArrangedSubviews:@[name, subtitle]];
    text.axis = UILayoutConstraintAxisVertical; text.spacing = 5;
    UIImageView *chevron = [[UIImageView alloc] initWithImage:[UIImage systemImageNamed:@"chevron.right"]];
    chevron.tintColor = UIColor.tertiaryLabelColor; chevron.contentMode = UIViewContentModeCenter;
    [chevron.widthAnchor constraintEqualToConstant:14].active = YES;
    UIStackView *row = [[UIStackView alloc] initWithArrangedSubviews:@[icon, text, chevron]];
    row.spacing = 14; row.alignment = UIStackViewAlignmentCenter; row.userInteractionEnabled = NO;
    row.translatesAutoresizingMaskIntoConstraints = NO; [card addSubview:row];
    [NSLayoutConstraint activateConstraints:@[
        [material.leadingAnchor constraintEqualToAnchor:card.leadingAnchor], [material.trailingAnchor constraintEqualToAnchor:card.trailingAnchor],
        [material.topAnchor constraintEqualToAnchor:card.topAnchor], [material.bottomAnchor constraintEqualToAnchor:card.bottomAnchor],
        [row.leadingAnchor constraintEqualToAnchor:card.leadingAnchor constant:16], [row.trailingAnchor constraintEqualToAnchor:card.trailingAnchor constant:-16],
        [row.topAnchor constraintEqualToAnchor:card.topAnchor constant:18], [row.bottomAnchor constraintEqualToAnchor:card.bottomAnchor constant:-18]]];
    card.isAccessibilityElement = YES; card.accessibilityLabel = title; card.accessibilityValue = detail;
    card.accessibilityTraits = UIAccessibilityTraitButton;
    [card addAction:[UIAction actionWithHandler:^(UIAction *sender) { if (action) action(); }] forControlEvents:UIControlEventTouchUpInside];
    return card;
}
