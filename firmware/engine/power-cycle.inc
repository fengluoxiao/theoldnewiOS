/* GPL-2.0-or-later. Reuse the stopped machine, never rerun qemu_init().
 * All reset/runstate changes execute in the engine's input BH under the BQL. */
static int onios_power_status;
static int onios_host_is_foreground = 1;
bool onios_host_foreground(void) { return qatomic_read(&onios_host_is_foreground); }
void onios_set_host_foreground(bool active)
{
    qatomic_set(&onios_host_is_foreground, active);
    gles_host_set_allowed(active);  /* no implicit VM resume for a powered-off guest */
}
static void onios_power_on_bh(void *unused)
{
    if (!qemu_ios_ui_ready() || !qemu_ios_ui_guest_shutdown_confirmed() || runstate_is_running() ||
        !qatomic_read(&onios_host_is_foreground)) {
        qatomic_set(&onios_power_status, -1);
        fprintf(stderr,"[FIRMWARE-POWER] power-on refused: not stopped/confirmed/foreground\n");
        return;
    }
    qemu_ios_ui_cancel_input();
    qemu_system_reset(SHUTDOWN_CAUSE_HOST_QMP_SYSTEM_RESET);
    if (qemu_ios_ui_guest_shutdown_confirmed()) {
        qatomic_set(&onios_power_status, -2);
        fprintf(stderr,"[FIRMWARE-POWER] cold reset did not clear guest power-off state\n");
        return;
    }
    runstate_set(RUN_STATE_PRELAUNCH);
    vm_start();
    qatomic_set(&onios_power_status, runstate_is_running() ? 2 : -3);
    fprintf(stderr,"[FIRMWARE-POWER] reset-and-resume result=%d same-machine=1\n",qatomic_read(&onios_power_status));
}
int onios_power_on(void)
{
    if (!qemu_ios_ui_ready()) return 0;
    int state=qatomic_read(&onios_power_status);
    if (state==1 || qatomic_cmpxchg(&onios_power_status,state,1)!=state) return 0;
    qemu_ios_ui_input_later(onios_power_on_bh,NULL);
    return 1;
}
int onios_power_on_status(void) { return qatomic_read(&onios_power_status); }
