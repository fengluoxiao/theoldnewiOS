/* Actual power-control implementation with bounded fake QEMU services.
 * Checks ordering/admission only; this does not boot or reset a real guest. */
#include <stdbool.h>
#include <stdio.h>
#include <assert.h>
#define qatomic_read(p) (*(p))
#define qatomic_set(p,v) (*(p)=(v))
static int exchange(int *p,int old,int value){int r=*p;if(r==old)*p=value;return r;}
#define qatomic_cmpxchg exchange
enum {SHUTDOWN_CAUSE_HOST_QMP_SYSTEM_RESET=1,RUN_STATE_PRELAUNCH=2};
static bool ready=true,off=true,running=false,allowed=true,reset_fails=false;
static unsigned resets,starts,cancels;static void (*queued)(void *);
static bool qemu_ios_ui_ready(void){return ready;}
static bool qemu_ios_ui_guest_shutdown_confirmed(void){return off;}
static bool runstate_is_running(void){return running;}
static void gles_host_set_allowed(bool active){allowed=active;}
static void qemu_ios_ui_cancel_input(void){assert(!running);cancels++;}
static void qemu_system_reset(int reason){assert(reason==1 && !running && allowed);resets++;if(!reset_fails)off=false;}
static void runstate_set(int state){assert(state==2 && !off && !running);}
static void vm_start(void){assert(!off && !running);running=true;starts++;}
static void qemu_ios_ui_input_later(void (*fn)(void *),void *data){assert(!queued && !data);queued=fn;}
#include "../firmware/engine/power-cycle.inc"
static void drain(void){assert(queued);void (*fn)(void *)=queued;queued=NULL;fn(NULL);}
int main(void){
    for(unsigned cycle=0;cycle<2;cycle++){
        running=false;off=true;assert(onios_power_on());assert(!onios_power_on());
        assert(onios_power_on_status()==1 && resets==cycle);drain();
        assert(onios_power_on_status()==2 && running && !off && resets==cycle+1 && starts==cycle+1);
    }
    running=false;off=true;onios_set_host_foreground(false);assert(!allowed);
    assert(onios_power_on());drain();assert(onios_power_on_status()<0 && starts==2);
    onios_set_host_foreground(true);reset_fails=true;
    assert(onios_power_on());drain();assert(onios_power_on_status()==-2 && !running && starts==2);
    reset_fails=false;running=true;off=false;
    assert(onios_power_on());drain();assert(onios_power_on_status()==-1 && resets==3);
    ready=false;assert(!onios_power_on());
    puts("Offline retained-machine power contracts pass: two cycles, queued order, duplicate/background/live-machine rejection and reset-failure stop. No guest executed.");
}
