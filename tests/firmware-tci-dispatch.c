/* GPL-2.0-or-later. Differential instruction/ABI unit, no ARM guest or OS boot.
 * Real pinned decoder and both complete interpreter bodies; a bounded host
 * memory callback scaffold stands in for MMU services. Not an MMU/app test.
 */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>
#include <time.h>
#include <stdatomic.h>
#include <ffi/ffi.h>
#define QEMU_DISABLE_CFI
#define TCG_TARGET_NB_REGS 16
#define TCG_TARGET_REG_BITS 64
#define TCG_AREG0 14
#define TCG_REG_R0 0
#define TCG_REG_CALL_STACK 15
#define TCG_STATIC_CALL_ARGS_SIZE 1024
#define TCG_STATIC_FRAME_SIZE 4096
#define MAX_CALL_IARGS 16
#define DIV_ROUND_UP(a,b) (((a)+(b)-1)/(b))
#define tci_assert assert
#define g_assert_not_reached() abort()
#define smp_mb() atomic_thread_fence(memory_order_seq_cst)
typedef uint64_t tcg_target_ulong;
typedef int64_t tcg_target_long;
typedef unsigned TCGReg;
typedef unsigned MemOp,MemOpIdx;
enum {MO_UB=0,MO_UW=1,MO_UL=2,MO_UQ=3,MO_SB=4,MO_SW=5,MO_SL=6,MO_SIZE=3,MO_SSIZE=7};
static MemOp get_memop(MemOpIdx oi) {return oi>>4;}
typedef struct {uint64_t out[16]; uint64_t reads,writes; unsigned last_oi; uintptr_t last_ra;} CPUArchState;
static _Thread_local uintptr_t tci_tb_ptr;
static uint32_t extract32(uint32_t x,unsigned p,unsigned n) {return (x>>p)&(UINT32_MAX>>(32-n));}
static int32_t sextract32(uint32_t x,unsigned p,unsigned n) {return (int32_t)(x<<(32-p-n))>>(32-n);}
static uint64_t extract64(uint64_t x,unsigned p,unsigned n) {return (x>>p)&(UINT64_MAX>>(64-n));}
static int64_t sextract64(uint64_t x,unsigned p,unsigned n) {return (int64_t)(x<<(64-p-n))>>(64-n);}
static uint64_t deposit64(uint64_t x,unsigned p,unsigned n,uint64_t y) {
    uint64_t mask=(UINT64_MAX>>(64-n))<<p;return (x&~mask)|((y<<p)&mask);
}
static uint32_t rol32(uint32_t x,unsigned n) {n&=31;return n?(x<<n)|(x>>(32-n)):x;}
static uint32_t ror32(uint32_t x,unsigned n) {n&=31;return n?(x>>n)|(x<<(32-n)):x;}
static uint64_t rol64(uint64_t x,unsigned n) {n&=63;return n?(x<<n)|(x>>(64-n)):x;}
static uint64_t ror64(uint64_t x,unsigned n) {n&=63;return n?(x>>n)|(x<<(64-n)):x;}
static unsigned clz32(uint32_t x) {return x?__builtin_clz(x):32;}
static unsigned ctz32(uint32_t x) {return x?__builtin_ctz(x):32;}
static unsigned clz64(uint64_t x) {return x?__builtin_clzll(x):64;}
static unsigned ctz64(uint64_t x) {return x?__builtin_ctzll(x):64;}
static unsigned ctpop64(uint64_t x) {return __builtin_popcountll(x);}
#define bswap16 __builtin_bswap16
#define bswap32 __builtin_bswap32
#define bswap64 __builtin_bswap64
static void mulu64(uint64_t *lo,uint64_t *hi,uint64_t a,uint64_t b) {unsigned __int128 v=(unsigned __int128)a*b;*lo=v;*hi=v>>64;}
static void muls64(uint64_t *lo,uint64_t *hi,int64_t a,int64_t b) {__int128 v=(__int128)a*b;*lo=v;*hi=(unsigned __int128)v>>64;}
#define LD(name,type) static uint64_t helper_##name##_mmu(CPUArchState *e,uint64_t a,MemOpIdx oi,uintptr_t ra) { \
    type v;memcpy(&v,(void *)(uintptr_t)a,sizeof(v));e->reads++;e->last_oi=oi;e->last_ra=ra;return v;}
LD(ldub,uint8_t) LD(ldsb,int8_t) LD(lduw,uint16_t) LD(ldsw,int16_t) LD(ldul,uint32_t) LD(ldsl,int32_t) LD(ldq,uint64_t)
#define ST(name,type) static void helper_##name##_mmu(CPUArchState *e,uint64_t a,uint64_t v,MemOpIdx oi,uintptr_t ra) { \
    type x=v;memcpy((void *)(uintptr_t)a,&x,sizeof(x));e->writes++;e->last_oi=oi;e->last_ra=ra;}
ST(stb,uint8_t) ST(stw,uint16_t) ST(stl,uint32_t) ST(stq,uint64_t)
static int64_t g_get_monotonic_time(void) {struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return (int64_t)t.tv_sec*1000000+t.tv_nsec/1000;}
#include TCI_DISPATCH_CONTRACT
#define ONIOS_TCI_CONTRACT 1
#include "../firmware/engine/tci-dispatch.inc"

static uint32_t op3(TCGOpcode op,unsigned a,unsigned b,unsigned c) {return op|a<<8|b<<12|c<<16;}
static uint32_t imm(unsigned r,int v) {return INDEX_op_tci_movi|r<<8|((unsigned)v&0xfffff)<<12;}
static uint32_t ptr_op(TCGOpcode op,unsigned r,uint32_t *at,void *to) {
    intptr_t delta=(uint8_t *)to-(uint8_t *)(at+1);assert(delta>=-524288 && delta<524288);
    return op|r<<8|((uint32_t)delta&0xfffff)<<12;
}
static void equal_run(uint32_t *code,CPUArchState *a,CPUArchState *b) {
    uintptr_t x=onios_tci_switch_exec(a,code),y=onios_tci_thread_exec(b,code);
    assert(x==y && !memcmp(a,b,sizeof(*a)));
}
static uint64_t foreign64(uint64_t a,uint32_t b) {return (a<<33)^b^UINT64_C(0x123456789abcdef0);}
static uint32_t foreign32(uint64_t a,uint32_t b) {return (uint32_t)(a*b+17);}
typedef struct {uint64_t lo,hi;} Wide;
static Wide foreign128(uint64_t a,uint32_t b) {return (Wide){a+b,a^b};}
int main(void) {
    unsigned checked=0;
    TCGOpcode binary[]={INDEX_op_add,INDEX_op_sub,INDEX_op_mul,INDEX_op_and,INDEX_op_or,INDEX_op_xor,
        INDEX_op_andc,INDEX_op_orc,INDEX_op_eqv,INDEX_op_nand,INDEX_op_nor,INDEX_op_shl,INDEX_op_shr,
        INDEX_op_sar,INDEX_op_rotl,INDEX_op_rotr};
    for(unsigned seed=1;seed<=64;seed++) for(unsigned j=0;j<sizeof(binary)/sizeof(binary[0]);j++) {
        uint32_t code[]={imm(0,(int)seed*7919-262144),imm(1,seed%64),op3(binary[j],2,0,1),
            op3(INDEX_op_st,2,TCG_AREG0,0),INDEX_op_exit_tb};
        CPUArchState a={0},b={0};equal_run(code,&a,&b);checked++;
    }
    /* ALWAYS/NEVER are folded by TCG and cannot reach its interpreter. */
    TCGCond conds[]={TCG_COND_EQ,TCG_COND_NE,TCG_COND_LT,TCG_COND_GE,
        TCG_COND_LE,TCG_COND_GT,TCG_COND_LTU,TCG_COND_GEU,TCG_COND_LEU,TCG_COND_GTU,TCG_COND_TSTEQ,TCG_COND_TSTNE};
    for(unsigned j=0;j<sizeof(conds)/sizeof(conds[0]);j++) {
        uint32_t code[]={imm(0,-1),imm(1,7),op3(INDEX_op_setcond,2,0,1)|conds[j]<<20,
            op3(INDEX_op_st,2,TCG_AREG0,0),INDEX_op_exit_tb};
        CPUArchState a={0},b={0};equal_run(code,&a,&b);checked++;
    }
    for(unsigned m=0;m<7;m++) {
        uint64_t data=UINT64_C(0x80ff00ff80ff00ff);_Alignas(16) uint32_t code[10]={0};
        uintptr_t pointer=(uintptr_t)&data;memcpy(&code[8],&pointer,sizeof(pointer));
        code[0]=ptr_op(INDEX_op_tci_movl,1,&code[0],&code[8]);
        code[1]=op3(INDEX_op_qemu_ld,2,1,(m<<4)|3);
        code[2]=op3(INDEX_op_st,2,TCG_AREG0,0);code[3]=INDEX_op_mb;code[4]=INDEX_op_exit_tb;
        CPUArchState a={0},b={0};equal_run(code,&a,&b);assert(a.reads==1 && a.last_oi==((m<<4)|3));checked++;
    }
    ffi_type *args[]={&ffi_type_uint64,&ffi_type_uint32};ffi_cif cif;
    ffi_type wide={.size=0,.alignment=0,.type=FFI_TYPE_STRUCT};
    ffi_type *fields[]={&ffi_type_uint64,&ffi_type_uint64,NULL};wide.elements=fields;
    for(unsigned ret=1;ret<=3;ret++) {
        ffi_type *rtype=ret==1?&ffi_type_uint32:ret==2?&ffi_type_uint64:&wide;
        assert(ffi_prep_cif(&cif,FFI_DEFAULT_ABI,2,rtype,args)==FFI_OK);
        _Alignas(16) uint32_t code[20]={0};void *pair[2]={ret==1?(void *)foreign32:ret==2?(void *)foreign64:(void *)foreign128,&cif};
        memcpy(&code[16],pair,sizeof(pair));
        code[0]=imm(0,111);code[1]=imm(1,77);code[2]=op3(INDEX_op_st,0,TCG_REG_CALL_STACK,0);
        code[3]=op3(INDEX_op_st,1,TCG_REG_CALL_STACK,8);code[4]=ptr_op(INDEX_op_call,ret,&code[4],&code[16]);
        code[5]=op3(INDEX_op_st,0,TCG_AREG0,0);code[6]=op3(INDEX_op_st,1,TCG_AREG0,8);code[7]=INDEX_op_exit_tb;
        CPUArchState a={0},b={0};equal_run(code,&a,&b);
        if(ret==1) assert(a.out[0]==foreign32(111,77));
        if(ret==2) assert(a.out[0]==foreign64(111,77));
        if(ret==3) {Wide w=foreign128(111,77);assert(a.out[0]==w.lo && a.out[1]==w.hi);}
        checked++;
    }
    for(unsigned n=1;n<=32;n++) {
        uint32_t code[17];uint64_t expected[3];onios_tci_make_probe(code,n);
        onios_tci_probe_expected(expected,n);CPUArchState a={0},b={0};equal_run(code,&a,&b);
        assert(!memcmp(a.out,expected,sizeof(expected)));checked++;
    }
    /* Chained blocks and explicit exit tokens must retain the upstream ABI. */
    for(unsigned mode=0;mode<4;mode++) {
        _Alignas(16) uint32_t code[20]={0};
        uintptr_t target=(uintptr_t)&code[8];memcpy(&code[16],&target,sizeof(target));
        if(mode==0) code[0]=ptr_op(INDEX_op_br,0,&code[0],&code[8]);
        if(mode==1) code[0]=ptr_op(INDEX_op_goto_tb,0,&code[0],&code[16]);
        if(mode>=2) {
            code[0]=mode==3?imm(0,0):ptr_op(INDEX_op_tci_movl,0,&code[0],&code[16]);
            code[1]=op3(INDEX_op_goto_ptr,0,0,0);
        }
        code[8]=imm(1,123);code[9]=op3(INDEX_op_st,1,TCG_AREG0,0);
        code[10]=ptr_op(INDEX_op_exit_tb,0,&code[10],&code[16]);
        CPUArchState a={0},b={0};
        uintptr_t x=onios_tci_switch_exec(&a,code),y=onios_tci_thread_exec(&b,code);
        assert(x==y && !memcmp(&a,&b,sizeof(a)));
        assert(x==(mode==3?0:(uintptr_t)&code[16]) && a.out[0]==(mode==3?0:123));
        checked++;
    }
    onios_tci_choose();
    printf("Offline complete TCI dispatch bodies match: %u differential instruction/ABI cases; no ARM guest executed.\n",checked);
    return 0;
}
