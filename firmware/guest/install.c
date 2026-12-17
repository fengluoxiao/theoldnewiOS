/* GPL-2.0-or-later. Guest-side MobileInstallation client, interpreted by TCI.
 * This is an ARM32 helper, not native host code or guest-app AOT output. */
typedef unsigned long Size;
typedef const void *CF;
extern void *dlopen(const char *, int);
extern void *dlsym(void *, const char *);
extern long write(int,const void *,Size);
extern void _exit(int) __attribute__((noreturn));
static Size length(const char *s) { Size n=0;while(s[n])n++;return n; }
static void say(const char *s) { write(1,s,length(s)); }
__attribute__((used,noinline,noreturn)) void installer_main(int argc,char **argv) {
    if(argc!=2 || !argv[1] || argv[1][0]!='/') { say("Invalid staged IPA path\n");_exit(2); }
    void *cf=dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation",2);
    void *mi=dlopen("/System/Library/PrivateFrameworks/MobileInstallation.framework/MobileInstallation",2);
    CF (*string)(void *,const char *,unsigned)=cf?dlsym(cf,"CFStringCreateWithCString"):0;
    CF (*dictionary)(void *,const CF *,const CF *,long,const void *,const void *)=cf?dlsym(cf,"CFDictionaryCreate"):0;
    int (*install)(CF,CF,void *,void *)=mi?dlsym(mi,"MobileInstallationInstall"):0;
    const void *keys=cf?dlsym(cf,"kCFTypeDictionaryKeyCallBacks"):0;
    const void *values=cf?dlsym(cf,"kCFTypeDictionaryValueCallBacks"):0;
    if(!string || !dictionary || !install || !keys || !values) { say("MobileInstallation API unavailable on guest\n");_exit(3); }
    CF path=string(0,argv[1],0x08000100);
    CF key=string(0,"ApplicationType",0x08000100),value=string(0,"User",0x08000100);
    CF options=dictionary(0,&key,&value,1,keys,values);
    if(!path || !options) { say("Cannot construct installation request\n");_exit(4); }
    say("MobileInstallationInstall started\n");
    int status=install(path,options,0,0);
    if(status) { say("MobileInstallation rejected the IPA\n");_exit(5); }
    say("MobileInstallationInstall completed\n");_exit(0);
}
__attribute__((naked,used)) void _start(void) {
    __asm__ volatile("ldr r0, [sp]\nadd r1, sp, #4\nbl _installer_main\n");
}
