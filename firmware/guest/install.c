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
static void number(long value) {
    char buf[16];unsigned n=0;unsigned long v=value<0?(unsigned long)(-(value+1))+1:(unsigned long)value;
    do{buf[n++]='0'+v%10;v/=10;}while(v);if(value<0)say("-");while(n)write(1,&buf[--n],1);
}
static CF (*xml_data)(void *,CF);
static long (*data_length)(CF);
static const unsigned char *(*data_bytes)(CF);
static void (*release_cf)(CF);
static unsigned diagnostics_left=65536;
static unsigned callback_left=32768;
static void install_progress(CF info,void *context) {
    (void)context;
    if(!info || !xml_data || !data_length || !data_bytes || !release_cf || !callback_left)return;
    CF xml=xml_data(0,info);if(!xml)return;
    long size=data_length(xml);if(size>0) {
        unsigned count=(unsigned)size;if(count>16384)count=16384;if(count>callback_left)count=callback_left;
        say("[MobileInstallation callback]\n");write(1,data_bytes(xml),count);say("\n");diagnostics_left-=count;callback_left-=count;
    }release_cf(xml);
}
static void installation_log(long began) {
    void *(*make)(unsigned)=dlsym((void *)-2,"asl_new");
    int (*query)(void *,const char *,const char *,unsigned)=dlsym((void *)-2,"asl_set_query");
    void *(*search)(void *,void *)=dlsym((void *)-2,"asl_search");
    void *(*next)(void *)=dlsym((void *)-2,"aslresponse_next");
    const char *(*get)(void *,const char *)=dlsym((void *)-2,"asl_get");
    void (*free_query)(void *)=dlsym((void *)-2,"asl_free");
    void (*free_result)(void *)=dlsym((void *)-2,"aslresponse_free");
    if(!make||!query||!search||!next||!get||!free_query||!free_result) {say("Guest ASL diagnostics API unavailable\n");return;}
    char timestamp[16];unsigned n=0;unsigned long value=began>2?began-2:0;char reversed[16];
    do{reversed[n++]='0'+value%10;value/=10;}while(value);
    for(unsigned i=0;i<n;i++)timestamp[i]=reversed[n-1-i];timestamp[n]=0;
    void *q=make(1);if(!q)return;
    query(q,"Sender","installd",1);query(q,"Time",timestamp,0x0083); /* GREATER_EQUAL | NUMERIC */
    void *result=search(0,q);unsigned found=0;
    if(result) {
        void *entry;
        while(found<24 && diagnostics_left && (entry=next(result))) {
            const char *message=get(entry,"Message");if(!message)continue;
            unsigned size=length(message);if(size>4096)size=4096;if(size>diagnostics_left)size=diagnostics_left;
            say("[installd] ");write(1,message,size);say("\n");diagnostics_left-=size;found++;
        }free_result(result);
    }free_query(q);if(!found)say("No installd ASL messages returned for this request\n");
}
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
    xml_data=dlsym(cf,"CFPropertyListCreateXMLData");data_length=dlsym(cf,"CFDataGetLength");
    data_bytes=dlsym(cf,"CFDataGetBytePtr");release_cf=dlsym(cf,"CFRelease");
    long (*clock_time)(long *)=dlsym((void *)-2,"time");long began=clock_time?clock_time(0):0;
    say("MobileInstallationInstall started\n");
    int status=install(path,options,(void *)install_progress,0);
    if(status) {
        say("MobileInstallationInstall returned ");number(status);say("\n");
        int *(*error_address)(void)=dlsym((void *)-2,"__error");
        if(error_address){say("errno (diagnostic only): ");number(*error_address());say("\n");}
        if(began)installation_log(began);
        say("MobileInstallation rejected the IPA\n");_exit(5);
    }
    say("MobileInstallationInstall completed\n");_exit(0);
}
__attribute__((naked,used)) void _start(void) {
    __asm__ volatile("ldr r0, [sp]\nadd r1, sp, #4\nbl _installer_main\n");
}
