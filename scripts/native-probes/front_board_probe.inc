// Compiled only in the dedicated test host. This oracle reads public UIKit
// directly, independently of the Rust guest method declarations and fields.
uint32_t oldnewios_fb_ci_compare(uint64_t windowToken,const ONFrontBoardSnapshot *snapshot) {
    if(!NSThread.isMainThread||!windowToken||!snapshot)return 1;
    UIWindow *window=(__bridge UIWindow *)(void *)(uintptr_t)windowToken;
    UIWindowScene *scene=window.windowScene;
    if(!scene)return 2;
    if(snapshot->applicationState!=(int32_t)UIApplication.sharedApplication.applicationState)return 3;
    if(snapshot->activationState!=(int32_t)scene.activationState)return 4;
    if(snapshot->interfaceOrientation!=(int32_t)scene.interfaceOrientation)return 5;
    if(snapshot->connected!=[UIApplication.sharedApplication.connectedScenes containsObject:scene])return 6;
    if(fabsf(snapshot->brightness-(float)window.screen.brightness)>0.00001f)return 7;
    CGRect bounds=window.bounds;
    if(snapshot->x!=(float)bounds.origin.x||snapshot->y!=(float)bounds.origin.y||
       snapshot->width!=(float)bounds.size.width||snapshot->height!=(float)bounds.size.height||
       snapshot->scale!=(float)window.screen.scale)return 8;
    double actual=UIApplication.sharedApplication.backgroundTimeRemaining;
    if(snapshot->backgroundRemaining!=actual&&fabs(snapshot->backgroundRemaining-actual)>1.0)return 9;
    if(oldnewios_fb_open(0)!=0||oldnewios_fb_snapshot(0,NULL)!=0)return 10;
    return 0;
}
