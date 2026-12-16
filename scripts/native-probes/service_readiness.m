// Public native UIKit baseline, independent of the interpreter and its app.
// Distinguishes a simulator service/install failure from a compatibility test.
#import <UIKit/UIKit.h>
#include <stdlib.h>
@interface ONReadyScene:NSObject<UIWindowSceneDelegate>
@property(nonatomic,strong)UIWindow *window;
@end
@implementation ONReadyScene
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    if(![scene isKindOfClass:UIWindowScene.class])return;
    self.window=[[UIWindow alloc]initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController=[UIViewController new];
    [self.window makeKeyAndVisible];
    dispatch_async(dispatch_get_main_queue(),^{
        NSURL *docs=[NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject;
        const char *token=getenv("OLDNEWIOS_SERVICE_TOKEN");
        NSDictionary *report=@{@"token":token?@(token):@"",@"system_version":UIDevice.currentDevice.systemVersion,
            @"scene_connected":@YES,@"evidence":@"Independent native UIKit scene; no interpreter or original application test"};
        NSData *data=[NSJSONSerialization dataWithJSONObject:report options:0 error:NULL];
        BOOL ok=[data writeToURL:[docs URLByAppendingPathComponent:@"service-ready.json"] options:NSDataWritingAtomic error:NULL];
        exit(ok?0:2);
    });
}
@end
@interface ONReadyApp:NSObject<UIApplicationDelegate>
@end
@implementation ONReadyApp
- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)options{return YES;}
@end
int main(int argc,char **argv){@autoreleasepool{return UIApplicationMain(argc,argv,nil,NSStringFromClass(ONReadyApp.class));}}
