/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import <UIKit/UIKit.h>
#include <stdint.h>
#include <math.h>
int oldnewios_layout_direction(void){@autoreleasepool{NSString *language=NSLocale.preferredLanguages.firstObject;return language&&[NSLocale characterDirectionForLanguage:language]==NSLocaleLanguageDirectionRightToLeft?1:0;}}
@interface ONFittingProxy:UIView
@property(nonatomic) CGSize measuredIntrinsic;
@property(nonatomic,strong) UIView *firstBaselineProxy;
@property(nonatomic,strong) UIView *lastBaselineProxy;
@end
@implementation ONFittingProxy
- (CGSize)intrinsicContentSize{return self.measuredIntrinsic;}
- (UIView *)viewForFirstBaselineLayout{return self.firstBaselineProxy?:self;}
- (UIView *)viewForLastBaselineLayout{return self.lastBaselineProxy?:self;}
@end
static NSArray<ONFittingProxy *> *proxies(NSDictionary *record){
    if(![record isKindOfClass:NSDictionary.class])return nil;
    NSArray *nodes=record[@"views"],*rules=record[@"constraints"];
    if(![nodes isKindOfClass:NSArray.class]||!nodes.count||![rules isKindOfClass:NSArray.class])return nil;
    NSMutableArray<ONFittingProxy *> *views=[NSMutableArray new];
    for(NSUInteger index=0;index<nodes.count;index++){
        NSDictionary *node=nodes[index];NSArray *f=node[@"frame"],*i=node[@"intrinsic"],*m=node[@"margins"];
        if(f.count!=4||i.count!=2||m.count!=4)return nil;
        for(NSNumber *number in f)if(!isfinite(number.doubleValue))return nil;
        ONFittingProxy *view=[[ONFittingProxy alloc]initWithFrame:CGRectMake([f[0]doubleValue],[f[1]doubleValue],[f[2]doubleValue],[f[3]doubleValue])];
        view.measuredIntrinsic=CGSizeMake([i[0]doubleValue],[i[1]doubleValue]);
        view.translatesAutoresizingMaskIntoConstraints=[node[@"translates"]boolValue];view.autoresizingMask=[node[@"mask"]unsignedIntegerValue];
        view.semanticContentAttribute=[node[@"direction"]intValue]==1?UISemanticContentAttributeForceRightToLeft:UISemanticContentAttributeForceLeftToRight;
        view.layoutMargins=UIEdgeInsetsMake([m[0]doubleValue],[m[1]doubleValue],[m[2]doubleValue],[m[3]doubleValue]);
        NSArray *baseline=node[@"baseline"];
        if(baseline.count==2){CGFloat first=[baseline[0]doubleValue],last=[baseline[1]doubleValue];
            if(first>=0&&isfinite(first)){view.firstBaselineProxy=[[UIView alloc]initWithFrame:CGRectMake(0,first,0,0)];[view addSubview:view.firstBaselineProxy];}
            if(last>=0&&isfinite(last)){view.lastBaselineProxy=[[UIView alloc]initWithFrame:CGRectMake(0,view.bounds.size.height-last,0,0)];view.lastBaselineProxy.autoresizingMask=UIViewAutoresizingFlexibleTopMargin;[view addSubview:view.lastBaselineProxy];}}
        NSArray *hugging=node[@"hugging"],*resistance=node[@"resistance"];if(hugging.count!=2||resistance.count!=2)return nil;
        for(int axis=0;axis<2;axis++){
            [view setContentHuggingPriority:[hugging[axis]floatValue] forAxis:axis];
            [view setContentCompressionResistancePriority:[resistance[axis]floatValue] forAxis:axis];
        }
        NSInteger parent=[node[@"parent"]integerValue];
        if(index){if(parent<0||(NSUInteger)parent>=views.count)return nil;[views[(NSUInteger)parent]addSubview:view];}
        [views addObject:view];
    }
    NSMutableArray *active=[NSMutableArray new];
    for(NSArray *r in rules){
        if(r.count!=8)return nil;NSInteger first=[r[0]integerValue],second=[r[3]integerValue];
        if(first<0||(NSUInteger)first>=views.count||second>=(NSInteger)views.count)return nil;
        NSLayoutConstraint *c=[NSLayoutConstraint constraintWithItem:views[(NSUInteger)first] attribute:[r[1]integerValue] relatedBy:[r[2]integerValue] toItem:second<0?nil:views[(NSUInteger)second] attribute:[r[4]integerValue] multiplier:[r[5]doubleValue] constant:[r[6]doubleValue]];
        c.priority=[r[7]floatValue];[active addObject:c];
    }
    [NSLayoutConstraint activateConstraints:active];return views;
}
static NSDictionary *record(const uint8_t *data,size_t length){
    return data?[NSPropertyListSerialization propertyListWithData:[NSData dataWithBytes:data length:length] options:NSPropertyListImmutable format:NULL error:NULL]:nil;
}
int oldnewios_layout_fitting(const uint8_t *data,size_t length,float w,float h,float hp,float vp,float *result){
    if(!data||!result||!isfinite(w)||!isfinite(h)||!isfinite(hp)||!isfinite(vp)||w<0||h<0||hp<=0||vp<=0||hp>1000||vp>1000)return 0;
    @autoreleasepool{
        NSDictionary *r=record(data,length);__block CGSize size=CGSizeZero;__block BOOL ok=NO;
        void(^solve)(void)=^{@autoreleasepool{@try{
            NSArray<ONFittingProxy *> *views=proxies(r);if(!views.count)return;
            size=[views[0]systemLayoutSizeFittingSize:CGSizeMake(w,h) withHorizontalFittingPriority:hp verticalFittingPriority:vp];
            ok=isfinite(size.width)&&isfinite(size.height)&&size.width>=0&&size.height>=0;
        }@catch(NSException *exception){NSLog(@"[LAYOUT-FITTING] %@",exception.reason);}}};
        if(NSThread.isMainThread)solve();else dispatch_sync(dispatch_get_main_queue(),solve);
        if(ok){result[0]=(float)size.width;result[1]=(float)size.height;}return ok?1:0;
    }
}
int oldnewios_layout_frames(const uint8_t *data,size_t length,float *frames,size_t count){
    if(!data||!frames||!count)return 0;
    @autoreleasepool{
        NSDictionary *r=record(data,length);__block BOOL ok=NO;
        void(^solve)(void)=^{@autoreleasepool{@try{
            NSArray<ONFittingProxy *> *views=proxies(r);if(views.count!=count)return;
            [views[0]setNeedsLayout];[views[0]layoutIfNeeded];
            for(NSUInteger i=0;i<count;i++){CGRect f=views[i].frame;
                if(!isfinite(f.origin.x)||!isfinite(f.origin.y)||!isfinite(f.size.width)||!isfinite(f.size.height))return;
                frames[i*4]=f.origin.x;frames[i*4+1]=f.origin.y;frames[i*4+2]=f.size.width;frames[i*4+3]=f.size.height;}
            ok=YES;
        }@catch(NSException *exception){NSLog(@"[LAYOUT-FITTING] %@",exception.reason);}}};
        if(NSThread.isMainThread)solve();else dispatch_sync(dispatch_get_main_queue(),solve);return ok?1:0;
    }
}
