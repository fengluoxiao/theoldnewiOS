/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import <Foundation/Foundation.h>
#import <JavaScriptCore/JavaScriptCore.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

// Let the host distinguish an explicitly converted nil object from the result
// of a native JSExport callback. These are separate public JSC conversion paths.
@protocol ONJSNilExport <JSExport>
- (id)nilResult;
@end
@interface ONJSNilValue : NSObject <ONJSNilExport>
@end
@implementation ONJSNilValue
- (id)nilResult{return nil;}
@end

// JavaScriptCore must use a native pthread stack. Guest callbacks are serviced
// by the interpreter's owning coroutine, never by entering it on this stack.
@interface ONJSTask : NSObject
@property(nonatomic,strong) NSDictionary *command;
@property(nonatomic,strong) NSDictionary *result;
@property(nonatomic,strong) NSMutableArray *events;
@property(nonatomic) BOOL done;
@end
@implementation ONJSTask
@end
@interface ONJSReply : NSObject
@property(nonatomic,strong) NSDictionary *value;
@end
@implementation ONJSReply
@end
@interface ONJSWorker : NSObject
@property(nonatomic,strong) NSCondition *condition;
@property(nonatomic,strong) NSMutableArray<ONJSTask *> *commands;
@property(nonatomic,strong) NSMutableDictionary<NSNumber *,id> *references;
@property(nonatomic,strong) NSMutableDictionary<NSNumber *,NSNumber *> *identities;
@property(nonatomic,strong) NSMutableDictionary<NSNumber *,ONJSReply *> *replies;
@property(nonatomic,strong) NSMutableDictionary<NSNumber *,NSObject *> *owners;
@property(nonatomic,strong) NSMutableDictionary<NSNumber *,NSCountedSet<NSObject *> *> *ownerValues;
@property(nonatomic,strong) NSMutableDictionary<NSNumber *,JSValue *> *factories;
@property(nonatomic,strong) NSMapTable<JSContext *,NSNumber *> *contexts;
@property(nonatomic,strong) NSMapTable<JSContext *,NSMutableDictionary<NSNumber *,JSManagedValue *> *> *proxies;
@property(nonatomic,strong) NSMutableArray<ONJSTask *> *active;
@property(nonatomic,strong) NSThread *thread;
@property(nonatomic,strong) JSVirtualMachine *vm;
@property(nonatomic) uint64_t nextReference;
@property(nonatomic) uint64_t nextReply;
@property(nonatomic) BOOL closed;
- (void)run;
- (void)execute:(ONJSTask *)task;
@end
static NSNumber *store(ONJSWorker *worker,id object) {
    if(!object)return @0;
    NSNumber *token=@(++worker.nextReference);worker.references[token]=object;return token;
}
static JSContext *context(ONJSWorker *worker,NSDictionary *command) {
    id value=worker.references[command[@"context"]];
    if(![value isKindOfClass:JSContext.class])@throw [NSException exceptionWithName:NSInvalidArgumentException reason:@"Invalid JavaScript context handle" userInfo:nil];
    return value;
}
static JSValue *decode(ONJSWorker *,JSContext *,NSDictionary *);
static NSDictionary *objectWire(ONJSWorker *,JSContext *,JSValue *,NSUInteger,NSMutableSet *);
static JSValue *guestCall(ONJSWorker *worker,JSContext *ctx,NSNumber *target,NSString *op,NSString *name,NSArray<JSValue *> *arguments,JSValue *receiver,JSValue *callee) {
    ONJSTask *task=worker.active.lastObject;
    if(!task){ctx.exception=[JSValue valueWithNewErrorFromMessage:@"Guest callback has no active interpreter request" inContext:ctx];return [JSValue valueWithUndefinedInContext:ctx];}
    NSMutableArray *handles=[NSMutableArray new];for(JSValue *argument in arguments)[handles addObject:store(worker,argument)];
    NSNumber *identifier=@(++worker.nextReply);ONJSReply *reply=[ONJSReply new];
    [worker.condition lock];worker.replies[identifier]=reply;
    [task.events addObject:@{@"kind":@"callback",@"request":identifier,@"context":worker.contexts?[worker.contexts objectForKey:ctx]:@0,@"target":target,@"operation":op,@"name":name?:@"",@"arguments":handles,@"this":store(worker,receiver?:[JSValue valueWithUndefinedInContext:ctx]),@"callee":store(worker,callee?:[JSValue valueWithUndefinedInContext:ctx])}];
    [worker.condition broadcast];[worker.condition unlock];
    // Nested guest calls can themselves call JSValue/JSContext. Process those
    // commands on this same native stack while awaiting the synchronous reply.
    NSDictionary *response;
    for(;;){
        [worker.condition lock];
        if(reply.value||worker.closed){response=reply.value;[worker.replies removeObjectForKey:identifier];[worker.condition unlock];break;}
        ONJSTask *nested=worker.commands.firstObject;
        if(nested){[worker.commands removeObjectAtIndex:0];[worker.condition unlock];[worker execute:nested];}
        else{[worker.condition wait];[worker.condition unlock];}
    }
    if(!response){ctx.exception=[JSValue valueWithNewErrorFromMessage:@"JavaScript VM closed during callback" inContext:ctx];return [JSValue valueWithUndefinedInContext:ctx];}
    if(response[@"error"]){ctx.exception=[JSValue valueWithNewErrorFromMessage:response[@"error"] inContext:ctx];return [JSValue valueWithUndefinedInContext:ctx];}
    return decode(worker,ctx,response[@"value"]?:@{@"kind":@"undefined"});
}
// A proxy's JS lifetime makes the corresponding external ObjC node reachable
// to JSC. Its ARM address stays internal; the weak map is private to the VM.
static NSObject *externalNode(ONJSWorker *worker, NSNumber *key) {
    NSObject *node=worker.owners[key];
    if (node) return node;
    node=[NSObject new];
    worker.owners[key]=node;
    for (JSContext *ctx in worker.proxies.keyEnumerator) {
        JSManagedValue *managed=[worker.proxies objectForKey:ctx][key];
        JSValue *value=managed.value;
        if (value) [worker.factories[[worker.contexts objectForKey:ctx]]
                    invokeMethod:@"anchor" withArguments:@[value,node]];
    }
    return node;
}
static void releaseExternal(ONJSWorker *worker, NSNumber *key) {
    NSObject *node=worker.owners[key];
    if (!node) return;
    for (NSNumber *source in worker.ownerValues.allKeys) {
        NSCountedSet *edges=worker.ownerValues[source];
        NSArray *targets=[source isEqual:key] ? edges.allObjects : @[node];
        for (NSObject *target in targets) {
            while ([edges countForObject:target]) {
                [worker.vm removeManagedReference:target withOwner:worker.owners[source]];
                [edges removeObject:target];
            }
        }
        if (!edges.count) [worker.ownerValues removeObjectForKey:source];
    }
    [worker.owners removeObjectForKey:key];
}
static JSValue *proxy(ONJSWorker *worker,JSContext *ctx,NSDictionary *description) {
    NSNumber *target=description[@"id"];
    NSMutableDictionary<NSNumber *,JSManagedValue *> *cache=[worker.proxies objectForKey:ctx];
    JSValue *existing=cache[target].value;if(existing)return existing;
    __weak ONJSWorker *weakWorker=worker;__weak JSContext *weakContext=ctx;
    JSValue *(^invoke)(NSString *,NSString *,JSValue *,JSValue *,JSValue *)=^JSValue *(NSString *operation,NSString *name,JSValue *args,JSValue *receiver,JSValue *callee){
        ONJSWorker *owner=weakWorker;JSContext *current=weakContext;if(!owner||!current)return nil;
        NSMutableArray *values=[NSMutableArray new];uint32_t length=[args[@"length"] toUInt32];
        for(uint32_t index=0;index<length;index++)[values addObject:args[index]];
        return guestCall(owner,current,target,operation,name,values,receiver,callee);
    };
    JSValue *factory=worker.factories[[worker.contexts objectForKey:ctx]];
    JSValue *value=[factory invokeMethod:@"wrap" withArguments:@[description,invoke]];
    cache[target]=[JSManagedValue managedValueWithValue:value];
    if (worker.owners[target]) [factory invokeMethod:@"anchor" withArguments:@[value,worker.owners[target]]];
    return value;
}
static JSValue *decodeGraph(ONJSWorker *worker,JSContext *ctx,NSDictionary *wire,NSMutableDictionary *memo) {
    NSString *kind=wire[@"kind"];
    if([kind isEqual:@"undefined"])return [JSValue valueWithUndefinedInContext:ctx];
    if([kind isEqual:@"objc_nil"])return [JSValue valueWithObject:nil inContext:ctx];
    if([kind isEqual:@"objc_nil_return"])return worker.factories[[worker.contexts objectForKey:ctx]][@"nilReturnValue"];
    if([kind isEqual:@"null"])return [JSValue valueWithNullInContext:ctx];
    if([kind isEqual:@"handle"]){id value=worker.references[wire[@"id"]];if([value isKindOfClass:JSValue.class]&&[[value context] virtualMachine]==ctx.virtualMachine)return [value context]==ctx?value:[JSValue valueWithJSValueRef:[value JSValueRef] inContext:ctx];@throw [NSException exceptionWithName:NSInvalidArgumentException reason:@"Invalid or cross-context JSValue handle" userInfo:nil];}
    if([kind isEqual:@"proxy"])return proxy(worker,ctx,wire);
    if([kind isEqual:@"link"]){JSValue *linked=memo[wire[@"id"]];if(!linked)@throw [NSException exceptionWithName:NSInvalidArgumentException reason:@"Invalid cyclic object reference" userInfo:nil];return linked;}
    if([kind isEqual:@"array"]){JSValue *array=[JSValue valueWithNewArrayInContext:ctx];if(wire[@"id"])memo[wire[@"id"]]=array;uint32_t index=0;for(NSDictionary *item in wire[@"value"])array[index++]=decodeGraph(worker,ctx,item,memo);return array;}
    if([kind isEqual:@"dictionary"]){JSValue *object=[JSValue valueWithNewObjectInContext:ctx];if(wire[@"id"])memo[wire[@"id"]]=object;for(NSString *key in wire[@"value"])object[key]=decodeGraph(worker,ctx,wire[@"value"][key],memo);return object;}
    if([kind isEqual:@"error"])return [JSValue valueWithNewErrorFromMessage:wire[@"value"]?:@"Error" inContext:ctx];
    if([kind isEqual:@"date"])return [JSValue valueWithObject:[NSDate dateWithTimeIntervalSince1970:[wire[@"value"] doubleValue]/1000.0] inContext:ctx];
    if([kind isEqual:@"bool"])return [JSValue valueWithBool:[wire[@"value"] boolValue] inContext:ctx];
    if([kind isEqual:@"number"])return [JSValue valueWithDouble:[wire[@"value"] doubleValue] inContext:ctx];
    if([kind isEqual:@"string"])return [JSValue valueWithObject:wire[@"value"]?:@"" inContext:ctx];
    @throw [NSException exceptionWithName:NSInvalidArgumentException reason:@"Unsupported JavaScript value encoding" userInfo:nil];
}
static JSValue *decode(ONJSWorker *worker,JSContext *ctx,NSDictionary *wire) {return decodeGraph(worker,ctx,wire,[NSMutableDictionary new]);}
static NSDictionary *objectWire(ONJSWorker *worker,JSContext *ctx,JSValue *value,NSUInteger depth,NSMutableSet *seen) {
    if(value.isUndefined)return @{@"kind":@"undefined"};
    if(value.isNull)return @{@"kind":@"null"};
    if(value.isBoolean)return @{@"kind":@"bool",@"value":@(value.toBool)};
    if(value.isString)return @{@"kind":@"string",@"value":value.toString?:@""};
    if(value.isDate)return @{@"kind":@"date",@"value":@(value.toDate.timeIntervalSince1970*1000.0)};
    if(value.isNumber)return @{@"kind":@"number",@"value":@(value.toDouble)};
    JSValue *factory=worker.factories[[worker.contexts objectForKey:ctx]];
    JSValue *guest=[factory invokeMethod:@"identity" withArguments:@[value]];
    // JavaScript represents all numbers as doubles. The wire identity is an
    // ARM32 object reference, so box an integer rather than NSNumber<double>.
    if(!guest.isUndefined)return @{@"kind":@"guest",@"id":@(guest.toUInt32)};
    // Object cycles and executable values retain JavaScript identity instead
    // of turning into fabricated dictionaries or recursively serializing.
    NSNumber *identity=@((uintptr_t)value.JSValueRef);
    if(!value.isObject||depth>=64||[seen containsObject:identity]||JSObjectIsFunction(ctx.JSGlobalContextRef,JSValueToObject(ctx.JSGlobalContextRef,value.JSValueRef,NULL)))return @{@"kind":@"handle",@"id":store(worker,value)};
    [seen addObject:identity];NSDictionary *result;
    if(value.isArray){NSMutableArray *items=[NSMutableArray new];uint32_t length=[value[@"length"] toUInt32];for(uint32_t i=0;i<length;i++)[items addObject:objectWire(worker,ctx,value[i],depth+1,seen)];result=@{@"kind":@"array",@"value":items};}
    else{NSMutableDictionary *items=[NSMutableDictionary new];JSValue *keys=[ctx[@"Object"] invokeMethod:@"keys" withArguments:@[value]];for(NSString *key in keys.toArray)items[key]=objectWire(worker,ctx,value[key],depth+1,seen);result=@{@"kind":@"dictionary",@"value":items};}
    [seen removeObject:identity];return result;
}
static NSDictionary *perform(ONJSWorker *worker,NSDictionary *command) {
    NSString *operation=command[@"operation"];
    if([operation isEqual:@"release"]){[worker.references removeObjectForKey:command[@"target"]];return @{};}
    if([operation isEqual:@"context"]){
        JSContext *ctx=[[JSContext alloc]initWithVirtualMachine:worker.vm];NSNumber *token=store(worker,ctx);[worker.contexts setObject:token forKey:ctx];
        JSValue *factory=[ctx evaluateScript:@"(function(){const ids=new WeakMap(),anchors=new WeakMap(),prototypes=new Map();function proto(n,ancestors){if(!prototypes.has(n))prototypes.set(n,Object.create(ancestors&&ancestors.length?proto(ancestors[0],ancestors.slice(1)):Object.prototype));return prototypes.get(n)}return {identity:x=>ids.get(x),anchor:(p,a)=>{anchors.set(p,a)},wrap:function(d,invoke){const methods=new Set(d.methods),properties=d.properties,cache=new Map();const target=(d.class||d.callable)?function(){}:Object.create(proto(d.name,d.ancestry));if(d.class)target.prototype=proto(d.name,d.ancestry);let p;const handler={get(t,k,r){if(typeof k==='symbol')return Reflect.get(t,k,r);if(Object.prototype.hasOwnProperty.call(properties,k))return invoke('get',k,[],p,undefined);if(methods.has(k)){if(!cache.has(k)){const f=function(...args){return invoke('call',k,args,this,f)};cache.set(k,f)}return cache.get(k)}return Reflect.get(t,k,r)},set(t,k,v,r){if(Object.prototype.hasOwnProperty.call(properties,k)){if(!properties[k])return false;invoke('set',k,[v],p,undefined);return true}return Reflect.set(t,k,v,r)},has(t,k){return methods.has(k)||Object.prototype.hasOwnProperty.call(properties,k)||Reflect.has(t,k)},ownKeys(t){return [...new Set([...Reflect.ownKeys(t),...methods,...Object.keys(properties)])]},getOwnPropertyDescriptor(t,k){return Reflect.getOwnPropertyDescriptor(t,k)||((methods.has(k)||Object.prototype.hasOwnProperty.call(properties,k))?{enumerable:true,configurable:true}:undefined)},apply(t,r,args){return invoke('block','',args,r,p)},construct(t,args){if(!d.class)throw new TypeError('Block is not a constructor');return invoke('construct','',args,undefined,p)}};p=new Proxy(target,handler);if(d.class)Object.defineProperty(target.prototype,'constructor',{value:p,writable:true,configurable:true});ids.set(p,d.id);return p}}})()"];
        if(ctx.exception)@throw [NSException exceptionWithName:NSInternalInconsistencyException reason:ctx.exception.toString userInfo:nil];
        JSValue *nilSource=[JSValue valueWithObject:[ONJSNilValue new] inContext:ctx];
        factory[@"nilReturnValue"]=[nilSource invokeMethod:@"nilResult" withArguments:@[]];
        worker.factories[token]=factory;[worker.proxies setObject:[NSMutableDictionary new] forKey:ctx];return @{@"value":token};
    }
    if ([operation isEqual:@"ownerRelease"]) {
        releaseExternal(worker,command[@"owner"]);
        return @{};
    }
    if ([operation isEqual:@"managedAdd"] || [operation isEqual:@"managedRemove"]) {
        BOOL add=[operation isEqual:@"managedAdd"];
        NSNumber *key=command[@"owner"], *object=command[@"object"];
        NSObject *owner=add ? externalNode(worker,key) : worker.owners[key];
        NSObject *value=object ? (add ? externalNode(worker,object) : worker.owners[object])
                               : worker.references[command[@"target"]];
        if (!owner || !value) return @{};
        NSCountedSet *edges=worker.ownerValues[key];
        if (add) {
            if (!edges) worker.ownerValues[key]=edges=[NSCountedSet new];
            [edges addObject:value];
            [worker.vm addManagedReference:value withOwner:owner];
        } else if ([edges countForObject:value]) {
            [worker.vm removeManagedReference:value withOwner:owner];
            [edges removeObject:value];
            if (!edges.count) [worker.ownerValues removeObjectForKey:key];
        }
        return @{};
    }
    JSContext *ctx=context(worker,command);JSValue *value=worker.references[command[@"target"]];if(!value)value=[JSValue valueWithUndefinedInContext:ctx];JSValue *result;
    if([operation isEqual:@"evaluate"])result=[ctx evaluateScript:command[@"script"]?:@"" withSourceURL:[NSURL URLWithString:command[@"url"]?:@"oldnewios://script"]];
    else if([operation isEqual:@"make"])result=decode(worker,ctx,command[@"value"]);
    else if([operation isEqual:@"guestIdentity"]){
        JSValue *guest=[worker.factories[command[@"context"]] invokeMethod:@"identity" withArguments:@[value]];
        return @{@"id":@(guest.toUInt32)};
    }
    else if([operation isEqual:@"collect"]){JSGarbageCollect(ctx.JSGlobalContextRef);return @{};}
    else if([operation isEqual:@"identity"]){NSNumber *key=@((uint64_t)(uintptr_t)value.JSValueRef);NSNumber *identity=worker.identities[key];if(!identity){identity=@(++worker.nextReference);worker.identities[key]=identity;}return @{@"id":identity};}
    else if([operation isEqual:@"clone"])result=value;
    else if([operation isEqual:@"global"])result=ctx.globalObject;
    else if([operation isEqual:@"exception"])result=ctx.exception;
    else if([operation isEqual:@"setException"]){
        // Clearing the ObjC exception is not the same as throwing JS undefined.
        ctx.exception=[command[@"value"][@"kind"] isEqual:@"objc_nil"] ? nil : decode(worker,ctx,command[@"value"]);
        return @{};
    }
    else if([operation isEqual:@"setName"]){ctx.name=command[@"name"];return @{};}
    else if([operation isEqual:@"name"])return @{@"text":ctx.name?:@""};
    else if([operation isEqual:@"contextRelease"]){NSNumber *token=command[@"context"];[worker.factories removeObjectForKey:token];[worker.proxies removeObjectForKey:ctx];[worker.contexts removeObjectForKey:ctx];[worker.references removeObjectForKey:token];return @{};}
    else if([operation isEqual:@"regexp"])result=[ctx[@"RegExp"] constructWithArguments:@[command[@"pattern"]?:@"",command[@"flags"]?:@""]];
    else if([operation isEqual:@"define"]){[value defineProperty:command[@"name"] descriptor:decode(worker,ctx,command[@"value"])];return @{};}
    else if([operation isEqual:@"equal"])return @{@"bool":@([value isEqualWithTypeCoercionToObject:decode(worker,ctx,command[@"value"])])};
    else if([operation isEqual:@"instance"])return @{@"bool":@([value isInstanceOf:decode(worker,ctx,command[@"value"])])};
    else if([operation isEqual:@"evaluateC"]){
        JSStringRef script=JSStringCreateWithCFString((__bridge CFStringRef)(command[@"script"]?:@""));
        JSStringRef url=JSStringCreateWithCFString((__bridge CFStringRef)(command[@"url"]?:@""));
        JSValue *receiver=decode(worker,ctx,command[@"this"]);JSValueRef error=NULL;JSObjectRef object=NULL;
        if(!receiver.isUndefined&&!receiver.isNull)object=JSValueToObject(ctx.JSGlobalContextRef,receiver.JSValueRef,&error);
        JSValueRef raw=error?NULL:JSEvaluateScript(ctx.JSGlobalContextRef,script,object,url,[command[@"line"] intValue],&error);
        JSStringRelease(script);JSStringRelease(url);
        return @{@"value":store(worker,raw?[JSValue valueWithJSValueRef:raw inContext:ctx]:nil),@"exception":store(worker,error?[JSValue valueWithJSValueRef:error inContext:ctx]:nil)};
    }
    else if([operation isEqual:@"getC"]||[operation isEqual:@"setC"]||[operation isEqual:@"names"]){
        JSValueRef error=NULL;JSObjectRef object=JSValueToObject(ctx.JSGlobalContextRef,value.JSValueRef,&error);
        if(error)return @{@"value":@0,@"exception":store(worker,[JSValue valueWithJSValueRef:error inContext:ctx])};
        if([operation isEqual:@"names"]){JSPropertyNameArrayRef names=JSObjectCopyPropertyNames(ctx.JSGlobalContextRef,object);NSMutableArray *result=[NSMutableArray new];for(size_t i=0;i<JSPropertyNameArrayGetCount(names);i++){JSStringRef name=JSPropertyNameArrayGetNameAtIndex(names,i);NSString *text=CFBridgingRelease(JSStringCopyCFString(kCFAllocatorDefault,name));[result addObject:text?:@""];}JSPropertyNameArrayRelease(names);return @{@"names":result};}
        JSStringRef name=JSStringCreateWithCFString((__bridge CFStringRef)command[@"name"]);JSValueRef raw=NULL;
        if([operation isEqual:@"getC"])raw=JSObjectGetProperty(ctx.JSGlobalContextRef,object,name,&error);
        else{JSValue *item=decode(worker,ctx,command[@"value"]);JSObjectSetProperty(ctx.JSGlobalContextRef,object,name,item.JSValueRef,[command[@"attributes"] unsignedIntValue],&error);}
        JSStringRelease(name);return @{@"value":store(worker,raw?[JSValue valueWithJSValueRef:raw inContext:ctx]:nil),@"exception":store(worker,error?[JSValue valueWithJSValueRef:error inContext:ctx]:nil)};
    }
    else if([operation isEqual:@"toStringC"]){JSValueRef error=NULL;JSStringRef string=JSValueToStringCopy(ctx.JSGlobalContextRef,value.JSValueRef,&error);NSString *text=string?CFBridgingRelease(JSStringCopyCFString(kCFAllocatorDefault,string)):@"";if(string)JSStringRelease(string);return @{@"text":text?:@"",@"exception":store(worker,error?[JSValue valueWithJSValueRef:error inContext:ctx]:nil)};}
    else if([operation isEqual:@"get"])result=[value valueForProperty:command[@"name"]];
    else if([operation isEqual:@"set"]){[value setValue:decode(worker,ctx,command[@"value"]) forProperty:command[@"name"]];return @{};}
    else if([operation isEqual:@"delete"])return @{@"bool":@([value deleteProperty:command[@"name"]])};
    else if([operation isEqual:@"has"])return @{@"bool":@([value hasProperty:command[@"name"]])};
    else if([operation isEqual:@"call"]||[operation isEqual:@"construct"]||[operation isEqual:@"invoke"]){NSMutableArray *args=[NSMutableArray new];for(NSDictionary *wire in command[@"arguments"])[args addObject:decode(worker,ctx,wire)];if([operation isEqual:@"call"])result=[value callWithArguments:args];else if([operation isEqual:@"construct"])result=[value constructWithArguments:args];else result=[value invokeMethod:command[@"name"] withArguments:args];}
    else if([operation isEqual:@"convert"]){NSString *conversion=command[@"conversion"];if([conversion isEqual:@"date"]){NSDate *date=value.toDate;return date?@{@"number":@(date.timeIntervalSince1970*1000.0)}:@{@"null":@YES};}if([conversion isEqual:@"string"])return @{@"text":value.toString?:@""};if([conversion isEqual:@"number"])return @{@"number":@(value.toDouble)};if([conversion isEqual:@"bool"])return @{@"bool":@(value.toBool)};return @{@"object":objectWire(worker,ctx,value,0,[NSMutableSet new])};}
    else if([operation isEqual:@"type"]){return @{@"undefined":@(value.isUndefined),@"null":@(value.isNull),@"bool":@(value.isBoolean),@"number":@(value.isNumber),@"string":@(value.isString),@"object":@(value.isObject),@"array":@(value.isArray),@"date":@(value.isDate)};}
    else if([operation isEqual:@"strictEqual"])return @{@"bool":@([value isEqualToObject:decode(worker,ctx,command[@"value"])])};
    else if([operation isEqual:@"managed"]){return @{@"value":store(worker,[JSManagedValue managedValueWithValue:value])};}
    else if([operation isEqual:@"managedGet"]){JSManagedValue *managed=(id)value;result=managed.value;}

    else @throw [NSException exceptionWithName:NSInvalidArgumentException reason:[@"Unsupported JavaScript operation: " stringByAppendingString:operation?:@""] userInfo:nil];
    return @{@"value":store(worker,result)};
}
@implementation ONJSWorker
- (void)execute:(ONJSTask *)task {
    @autoreleasepool {
        [self.active addObject:task];NSDictionary *result;
        @try{result=perform(self,task.command);}@catch(NSException *e){result=@{@"error":e.reason?:e.name};}
        [self.active removeLastObject];[self.condition lock];task.result=result?:@{};task.done=YES;[self.condition broadcast];[self.condition unlock];
    }
}
- (void)run {
    @autoreleasepool {
        self.vm=[JSVirtualMachine new];
        for(;;){[self.condition lock];while(!self.commands.count&&!self.closed)[self.condition wait];if(self.closed){[self.condition unlock];break;}ONJSTask *task=self.commands.firstObject;[self.commands removeObjectAtIndex:0];[self.condition unlock];[self execute:task];}
        [self.ownerValues removeAllObjects];[self.owners removeAllObjects];[self.references removeAllObjects];[self.factories removeAllObjects];[self.proxies removeAllObjects];self.vm=nil;self.thread=nil;
    }
}
@end
void *oldnewios_jsc_vm_create(void) {
    @autoreleasepool {ONJSWorker *worker=[ONJSWorker new];worker.condition=[NSCondition new];worker.commands=[NSMutableArray new];worker.references=[NSMutableDictionary new];worker.identities=[NSMutableDictionary new];worker.replies=[NSMutableDictionary new];worker.owners=[NSMutableDictionary new];worker.ownerValues=[NSMutableDictionary new];worker.factories=[NSMutableDictionary new];worker.contexts=[NSMapTable weakToStrongObjectsMapTable];worker.proxies=[NSMapTable weakToStrongObjectsMapTable];worker.active=[NSMutableArray new];worker.thread=[[NSThread alloc]initWithTarget:worker selector:@selector(run) object:nil];worker.thread.name=@"OldNewiOS JavaScriptCore";[worker.thread start];return (__bridge_retained void *)worker;}
}
void oldnewios_jsc_vm_close(void *handle) {
    if(!handle)return;ONJSWorker *worker=(__bridge_transfer ONJSWorker *)handle;[worker.condition lock];worker.closed=YES;for(ONJSTask *task in worker.commands){task.result=@{@"error":@"JavaScript VM closed"};task.done=YES;}[worker.condition broadcast];[worker.condition unlock];
}
void *oldnewios_jsc_start(void *handle,const uint8_t *bytes,uint32_t length) {
    @autoreleasepool {ONJSWorker *worker=(__bridge ONJSWorker *)handle;ONJSTask *task=[ONJSTask new];task.events=[NSMutableArray new];task.command=[NSPropertyListSerialization propertyListWithData:[NSData dataWithBytes:bytes length:length] options:NSPropertyListImmutable format:NULL error:NULL];[worker.condition lock];if(worker.closed||![task.command isKindOfClass:NSDictionary.class]){task.result=@{@"error":@"Invalid JavaScript request or closed VM"};task.done=YES;}else [worker.commands addObject:task];[worker.condition broadcast];[worker.condition unlock];return (__bridge_retained void *)task;}
}
void *oldnewios_jsc_poll(void *handle,void *taskHandle,uint32_t *length) {
    @autoreleasepool {ONJSWorker *worker=(__bridge ONJSWorker *)handle;ONJSTask *task=(__bridge ONJSTask *)taskHandle;NSDictionary *event;[worker.condition lock];if(task.events.count){event=task.events.firstObject;[task.events removeObjectAtIndex:0];}else if(task.done)event=@{@"kind":@"result",@"value":task.result?:@{}};[worker.condition unlock];*length=0;if(!event)return NULL;NSData *data=[NSPropertyListSerialization dataWithPropertyList:event format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];if(data.length>UINT32_MAX)return NULL;void *copy=malloc(data.length?:1);if(!copy)return NULL;memcpy(copy,data.bytes,data.length);*length=(uint32_t)data.length;return copy;}
}
void oldnewios_jsc_reply(void *handle,uint64_t identifier,const uint8_t *bytes,uint32_t length) {
    @autoreleasepool {ONJSWorker *worker=(__bridge ONJSWorker *)handle;NSDictionary *response=[NSPropertyListSerialization propertyListWithData:[NSData dataWithBytes:bytes length:length] options:NSPropertyListImmutable format:NULL error:NULL];[worker.condition lock];worker.replies[@(identifier)].value=response?:@{@"error":@"Invalid guest callback response"};[worker.condition broadcast];[worker.condition unlock];}
}
void oldnewios_jsc_task_release(void *taskHandle) {if(taskHandle)CFBridgingRelease(taskHandle);}
void oldnewios_jsc_bytes_free(void *bytes) {free(bytes);}
