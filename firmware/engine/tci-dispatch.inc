/* GPL-2.0-or-later. Device comparison of two statically compiled interpreters.
 * No guest ARM code runs in this small selection check. The same bytecode and
 * operation bodies are used by both paths; this is not an animation FPS test.
 */
typedef uintptr_t (*OniosTciExec)(CPUArchState *, const void *);
static void onios_tci_make_probe(uint32_t *code, unsigned loops)
{
#define I(op,a,b,c) ((uint32_t)(op) | (a)<<8 | (b)<<12 | (c)<<16)
#define M(r,v) ((uint32_t)INDEX_op_tci_movi | (r)<<8 | (uint32_t)(v)<<12)
    code[0]=M(0,7); code[1]=M(1,9); code[2]=M(2,13);
    code[3]=M(3,loops); code[4]=M(4,7); code[5]=M(5,1);
    code[6]=I(INDEX_op_add,0,0,1); code[7]=I(INDEX_op_xor,1,1,2);
    code[8]=I(INDEX_op_mul,2,2,0); code[9]=I(INDEX_op_rotl,1,1,4);
    code[10]=I(INDEX_op_xor,0,0,2); code[11]=I(INDEX_op_sub,3,3,5);
    code[12]=(uint32_t)INDEX_op_brcond | 3u<<8 | ((uint32_t)-28 & 0xfffffu)<<12;
    code[13]=I(INDEX_op_st,0,TCG_AREG0,0);
    code[14]=I(INDEX_op_st,1,TCG_AREG0,8);
    code[15]=I(INDEX_op_st,2,TCG_AREG0,16); code[16]=INDEX_op_exit_tb;
#undef I
#undef M
}
static void onios_tci_probe_expected(uint64_t out[3], unsigned loops)
{
    uint64_t a=7,b=9,c=13;
    for (unsigned i=0;i<loops;i++) {
        a+=b; b^=c; c*=a; b=(b<<7)|(b>>57); a^=c;
    }
    out[0]=a; out[1]=b; out[2]=c;
}
static bool onios_tci_choose(void)
{
    uint32_t code[17]; uint64_t expected[3], got[3];
    const unsigned loops=20000;
    int64_t times[2]={INT64_MAX,INT64_MAX};
    OniosTciExec execs[2]={onios_tci_switch_exec,onios_tci_thread_exec};
    onios_tci_make_probe(code,loops); onios_tci_probe_expected(expected,loops);
    uintptr_t saved=tci_tb_ptr;
    for (unsigned trial=0;trial<4;trial++) for (unsigned order=0;order<2;order++) {
        unsigned which=(trial+order)&1;
        memset(got,0,sizeof(got));
        int64_t began=g_get_monotonic_time();
        uintptr_t result=execs[which]((CPUArchState *)got,code);
        int64_t elapsed=g_get_monotonic_time()-began;
        if (result || memcmp(got,expected,sizeof(got))) {
            tci_tb_ptr=saved;
            fprintf(stderr,"[FIRMWARE-TCI-DISPATCH] checksum=fail selected=switch\n");
            return false;
        }
        if (trial && elapsed<times[which]) times[which]=elapsed;
    }
    tci_tb_ptr=saved;
    bool choose=times[0]>0 && times[1]*100<times[0]*95;
    fprintf(stderr,"[FIRMWARE-TCI-DISPATCH] checksum=pass switch-us=%" PRId64
            " threaded-us=%" PRId64 " selected=%s synthetic-only=1\n",
            times[0],times[1],choose?"threaded":"switch");
    return choose;
}
#ifndef ONIOS_TCI_CONTRACT
uintptr_t QEMU_DISABLE_CFI tcg_qemu_tb_exec(CPUArchState *env, const void *stream)
{
    static gsize initialized;
    static OniosTciExec selected;
    if (g_once_init_enter(&initialized)) {
        selected=onios_tci_choose()?onios_tci_thread_exec:onios_tci_switch_exec;
        g_once_init_leave(&initialized,1);
    }
    return selected(env,stream);
}
#endif
