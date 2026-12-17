#import <Foundation/Foundation.h>
#include <assert.h>
#import "miniz.h"
#import "../firmware/ios/ZIPPath.h"
static NSError *Failure(NSString *reason) {return [NSError errorWithDomain:@"IPAContract" code:1 userInfo:@{NSLocalizedDescriptionKey:reason}];}
#import "../firmware/ios/GuestIPAArchive.inc"
int main(int argc,char **argv) { @autoreleasepool {
    assert(argc==2);NSURL *root=[NSURL fileURLWithPath:@(argv[1])];unsigned n=0;
    for(NSURL *file in [NSFileManager.defaultManager contentsOfDirectoryAtURL:root includingPropertiesForKeys:nil options:0 error:nil]) {
        NSError *error=nil;NSDictionary *info=GuestIPAMetadata(file,@"3.1.3",&error);
        if([file.lastPathComponent isEqual:@"valid.ipa"])assert(info && !error && [info[@"CFBundleIdentifier"] isEqual:@"example.fixture"]);
        else assert(!info && error);
        n++;
    }assert(n==5);puts("Offline IPA metadata contracts pass: payload/executable, traversal, multiple apps and minimum OS. No guest installation executed.");
}return 0;}
