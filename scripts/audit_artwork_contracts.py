"""Receiver-specific inventory of the shared artwork/effect contracts.

Required entries come from the original effect callers and the analyzer/result
protocol. Source presence is not callback/ABI/rendering validation. The report
also retains adjacent known gaps so they cannot disappear behind one fix.
"""
import argparse
import json
from pathlib import Path
from scan_cached_framework_contracts import host_classes, receiver_contract

REQUIRED = {
    'MPArtworkColorAnalyzer': ['+allocWithZone:', '-initWithImage:algorithm:', '-image', '-algorithm', '-analyzeWithCompletionHandler:', '-_fallbackColorAnalysis', '-dealloc'],
    'MPArtworkColorAnalysis': ['+supportsSecureCoding', '-backgroundColor', '-primaryTextColor', '-secondaryTextColor', '-isBackgroundColorLight', '-isPrimaryTextColorLight', '-isSecondaryTextColorLight', '-copyWithZone:', '-mutableCopyWithZone:', '-_copyWithClass:', '-initWithCoder:', '-encodeWithCoder:', '-dealloc'],
    'MPMutableArtworkColorAnalysis': ['-copyWithZone:', '-setBackgroundColor:', '-setPrimaryTextColor:', '-setSecondaryTextColor:', '-setBackgroundColorLight:', '-setPrimaryTextColorLight:', '-setSecondaryTextColorLight:'],
    'MPArtworkCatalog': ['+staticArtworkCatalogWithImage:', '-setDestination:configurationBlock:', '-requestImageWithCompletionHandler:', '-existingColorAnalysisWithAlgorithm:', '-requestColorAnalysisWithAlgorithm:completionHandler:', '-isArtworkVisuallyIdenticalToCatalog:', '-setFittingSize:', '-setDestinationScale:'],
    'UIImage': ['-artworkCatalog', '-setArtworkCatalog:', '-_applyBackdropViewSettings:includeTints:includeBlur:allowImageResizing:', '-imageFlippedForRightToLeftLayoutDirection'],
    'MPMediaItem': ['-artwork', '-artworkCatalog'],
    'MPAVItem': ['-artworkCatalogForPlaybackTime:'],
    'CAGradientLayer': ['+layer', '-colors', '-setColors:', '-locations', '-setLocations:', '-startPoint', '-setStartPoint:', '-endPoint', '-setEndPoint:', '-type', '-setType:', '-display'],
    'UIView': ['-systemLayoutSizeFittingSize:', '-systemLayoutSizeFittingSize:withHorizontalFittingPriority:verticalFittingPriority:', '-addConstraint:', '-removeConstraint:', '-addLayoutGuide:', '-_isInAWindow', '-effectiveUserInterfaceLayoutDirection'],
    'MPAVController': ['-state', '-togglePlaybackWithOptions:'],
    'UIViewController': ['-presentationController', '-transitionCoordinator'],
    'UIPresentationController': ['-initWithPresentedViewController:presentingViewController:', '-containerView', '-frameOfPresentedViewInContainerView'],
    'MPArtworkRepresentation': ['+representationWithSize:image:', '-image', '-representationSize'],
}
ADJACENT = {
    'UIImageView': ['-_setAnimatesContents:'],
    'CALayer': ['-setCompositingFilter:', '-setAllowsGroupBlending:'],
    '_UIBackdropView': ['-setGroupName:'],
    'CAGradientLayer': ['-initWithLayer:'],
    'MPArtworkCatalog': ['-initWithToken:dataSource:', '-requestFocusRegionsWithCompletionHandler:'],
}

def inspect(host, contracts):
    return [dict(receiver=receiver, selector=method[1:], kind=method[0], source_status=receiver_contract(host, receiver, method[0], method[1:]))
            for receiver, methods in contracts.items() for method in methods]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    host = host_classes(args.runtime)
    required = inspect(host, REQUIRED)
    missing = [item for item in required if item['source_status'] not in ('declared', 'constant_body')]
    report = dict(evidence='Prepared source inventory only; no new iOS execution or UI pass.', required=required,
                  missing_required=missing, adjacent_review=inspect(host, ADJACENT),
                  callback_abis={'analyzer': '(block, analyzer, analysis)', 'catalog_color_analysis': '(block, analysis)',
                                 'catalog_image': '(block, image)', 'catalog_configuration': '(block, destination, image)'},
                  remaining_behavior_gaps=['New layout, blend, backdrop, content-animation and transition behavior still requires device confirmation.',
                                           'Native color measurement/contrast selection does not reproduce Apple private palette algorithms.',
                                           'Interactive transition drivers, other private backdrop presets and non-axial gradients are outside this implementation.'])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(dict(required=len(required), missing_required=len(missing), output=str(args.output))))
    if missing:
        raise SystemExit('Required artwork declarations missing; inspect the report.')

if __name__ == '__main__':
    main()
