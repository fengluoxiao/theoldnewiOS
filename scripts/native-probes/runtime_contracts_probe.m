// Independent iOS27 libobjc oracle. No guest structures are used here.
#import <UIKit/UIKit.h>
#import <objc/runtime.h>
#include <stdint.h>
#include <string.h>
@interface ONRuntimeOracleParent : NSObject { @public id _parentValue; }
@end
@implementation ONRuntimeOracleParent
@end
@interface ONRuntimeOracleChild : ONRuntimeOracleParent { @public __weak id _childValue; }
@property(nonatomic,copy) NSString *label;
- (CGRect)rectangleWithMarker:(uint32_t)marker tail:(uint32_t)tail;
@end
@implementation ONRuntimeOracleChild
- (CGRect)rectangleWithMarker:(uint32_t)marker tail:(uint32_t)tail {
    return CGRectMake(marker,-(CGFloat)tail,123.5,45.25);
}
@end
uint32_t oldnewios_ci_native_runtime_contracts(void) {
    @autoreleasepool {
        uint32_t passed=0;
        Class cls=ONRuntimeOracleChild.class;
        Ivar parent=class_getInstanceVariable(cls,"_parentValue");
        Ivar child=class_getInstanceVariable(cls,"_childValue");
        unsigned count=0;Ivar *ivars=class_copyIvarList(cls,&count);BOOL own=NO;
        for(unsigned i=0;i<count;i++)if(ivars[i]==child)own=YES;
        if(parent && child && own && ivar_getOffset(child)>ivar_getOffset(parent) &&
           strcmp(ivar_getName(child),"_childValue")==0 && ivar_getTypeEncoding(child)[0]=='@')passed|=1;
        free(ivars);
        Method method=class_getInstanceMethod(cls,@selector(rectangleWithMarker:tail:));
        char *type=method_copyArgumentType(method,0);
        if(method_getNumberOfArguments(method)==4 && type && strcmp(type,"@")==0 &&
           !method_copyArgumentType(method,99))passed|=2;
        free(type);
        unsigned char buffer[8];memset(buffer,0xa5,sizeof(buffer));
        method_getReturnType(method,(char *)buffer+1,3);
        if(buffer[0]==0xa5 && memcmp(buffer+1,"{CG",3)==0 && buffer[4]==0xa5)passed|=4;
        objc_property_t property=class_getProperty(cls,"label");
        char *value=property_copyAttributeValue(property,"T");
        objc_property_attribute_t *attributes=property_copyAttributeList(property,&count);
        if(value && strcmp(value,"@\"NSString\"")==0 && count>=3 && attributes)passed|=8;
        free(value);free(attributes);
        uint32_t capture=37;
        IMP implementation=imp_implementationWithBlock(^uint64_t(id receiver,uint32_t a,uint32_t b,uint32_t c,uint32_t d,uint32_t e){
            return UINT64_C(0x1234567800000000)+capture+a+b*3+c*5+d*7+e*11;
        });
        uint64_t actual=((uint64_t(*)(id,SEL,uint32_t,uint32_t,uint32_t,uint32_t,uint32_t))implementation)
            ([ONRuntimeOracleChild new],@selector(description),5,7,11,13,17);
        if(actual==UINT64_C(0x123456780000018c) && imp_getBlock(implementation) &&
           imp_removeBlock(implementation) && !imp_getBlock(implementation))passed|=16;
        implementation=imp_implementationWithBlock(^CGRect(id receiver,uint32_t marker,uint32_t tail){
            return CGRectMake(marker,-(CGFloat)tail,123.5,45.25);
        });
        CGRect rectangle=((CGRect(*)(id,SEL,uint32_t,uint32_t))implementation)
            ([ONRuntimeOracleChild new],@selector(description),17,29);
        if(CGRectEqualToRect(rectangle,CGRectMake(17,-29,123.5,45.25)))passed|=32;
        imp_removeBlock(implementation);
        return passed;
    }
}
