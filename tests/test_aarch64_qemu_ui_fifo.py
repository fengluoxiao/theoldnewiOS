#!/usr/bin/env python3
"""Regression controls for ordering QEMU host-input and runstate requests.

The source assertions bind this control to the real UI bridge. The scheduling
control mirrors the pinned AioContext BH list semantics: scheduling different
BHs inserts them at the head, while a single drain BH carries a FIFO batch.
This is a Windows/offline logic check, not an iOS runtime test.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ.get(
    "ONIOS_UI_SOURCE_OVERRIDE",
    str(ROOT / "firmware/engine/aarch64_qemu_ui.c"),
))


def function_body(source: str, signature: str) -> str:
    """Return one C function body, respecting braces and quoted literals."""
    start = source.index(signature)
    opening = source.index("{", start)
    depth = 0
    quote = ""
    escaped = False
    for index in range(opening, len(source)):
        char = source[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
            continue
        if char in ("\"", "'"):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[opening + 1:index]
    raise AssertionError(f"unterminated C function: {signature}")


def old_aio_bh_poll_order(requests: list[str]) -> list[str]:
    """One oneshot BH per request: pinned QEMU inserts each at list head."""
    pending_bottom_halves: list[str] = []
    for request in requests:
        pending_bottom_halves.insert(0, request)
    return pending_bottom_halves


def fifo_drain_order(requests: list[str]) -> list[str]:
    """One pending wakeup drains the request list in enqueue order."""
    pending_bottom_halves = ["drain"] if requests else []
    fifo = list(requests)
    delivered: list[str] = []
    while pending_bottom_halves:
        pending_bottom_halves.pop(0)
        while fifo:
            delivered.append(fifo.pop(0))
    return delivered


def compiled_queue_harness(source: str) -> str:
    """Compile the actual extracted queue/scheduler/drain bodies with QEMU stubs."""
    definitions = """
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef void QEMUBHFunc(void *opaque);
typedef struct QEMUBH {
    QEMUBHFunc *callback;
    void *opaque;
    bool pending;
} QEMUBH;
typedef int AioContext;
typedef int pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER 0
static pthread_mutex_t session_lock;
static bool session_active;
static QEMUBH *request_bh;
static bool request_wake_pending;
static unsigned wake_count;
static AioContext main_context;
static int pthread_mutex_lock(pthread_mutex_t *mutex) { (void)mutex; return 0; }
static int pthread_mutex_unlock(pthread_mutex_t *mutex) { (void)mutex; return 0; }
static AioContext *qemu_get_aio_context(void) { return &main_context; }
static QEMUBH *aio_bh_new(AioContext *context, QEMUBHFunc *callback, void *opaque)
{
    QEMUBH *bh = (QEMUBH *)calloc(1, sizeof(*bh));
    (void)context;
    if (bh) { bh->callback = callback; bh->opaque = opaque; }
    return bh;
}
static void qemu_bh_schedule(QEMUBH *bh)
{
    if (!bh->pending) { bh->pending = true; wake_count++; }
}
static void g_free(void *pointer) { free(pointer); }
#define g_new(type, count) ((type *)calloc((count), sizeof(type)))
struct qemu_ui_request {
    struct qemu_ui_request *next;
    QEMUBHFunc *callback;
    void *opaque;
};
static struct qemu_ui_request *request_head;
static struct qemu_ui_request *request_tail;
"""
    implementations = []
    for signature, declaration in (
        ("static struct qemu_ui_request *qemu_ui_take_requests(",
         "static struct qemu_ui_request *qemu_ui_take_requests(void)"),
        ("static void qemu_ui_free_request(",
         "static void qemu_ui_free_request(struct qemu_ui_request *request)"),
        ("static void qemu_ui_drain_bh(",
         "static void qemu_ui_drain_bh(void *opaque)"),
        ("static int qemu_ui_schedule(",
         "static int qemu_ui_schedule(QEMUBHFunc *callback, void *opaque)"),
    ):
        implementations.append(declaration + " {" + function_body(source, signature) + "}")
    driver = """
struct event { int id; int enqueue_id; };
static int observed[8];
static size_t observed_count;
static void record_event(void *opaque)
{
    struct event *event = (struct event *)opaque;
    observed[observed_count++] = event->id;
    if (event->enqueue_id) {
        struct event *nested = g_new(struct event, 1);
        nested->id = event->enqueue_id;
        if (qemu_ui_schedule(record_event, nested) != 0) return;
    }
}
static void dispatch(void)
{
    if (request_bh && request_bh->pending) {
        request_bh->pending = false;
        request_bh->callback(request_bh->opaque);
    }
}
int main(void)
{
    session_active = true;
    const int ids[] = { 1, 2, 3 };
    for (size_t index = 0; index < 3; index++) {
        struct event *event = g_new(struct event, 1);
        event->id = ids[index];
        event->enqueue_id = index == 1 ? 4 : 0;
        if (qemu_ui_schedule(record_event, event) != 0) return 10;
    }
    if (wake_count != 1 || observed_count != 0) return 11;
    dispatch();
    if (observed_count != 3 || observed[0] != 1 || observed[1] != 2 || observed[2] != 3)
        return 12;
    if (wake_count != 2 || !request_bh->pending) return 13;
    dispatch();
    if (observed_count != 4 || observed[3] != 4 || request_bh->pending)
        return 14;
    if (wake_count != 2 || request_head || request_tail || request_wake_pending)
        return 15;
    puts("actual extracted FIFO callbacks: 1,2,3,4; wakes=2; status=pass");
    free(request_bh);
    return 0;
}
"""
    return definitions + "\n".join(implementations) + driver


class Aarch64QemuUiFifoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = SOURCE.read_text(encoding="utf-8")

    def test_pinned_qemu_negative_control_reverses_touch_sequence(self) -> None:
        events = ["BEGIN", "UPDATE", "END"]
        self.assertEqual(old_aio_bh_poll_order(events), ["END", "UPDATE", "BEGIN"])
        self.assertEqual(fifo_drain_order(events), events)

    def test_real_scheduler_uses_one_wakeup_and_appends_requests(self) -> None:
        self.assertNotIn("aio_bh_schedule_oneshot", self.source)
        schedule = function_body(self.source, "static int qemu_ui_schedule(")
        self.assertEqual(schedule.count("qemu_bh_schedule(request_bh)"), 1)
        self.assertIn("if (!request_wake_pending)", schedule)
        self.assertIn("request_tail->next = request;", schedule)
        self.assertIn("request_head = request;", schedule)
        self.assertIn("request_tail = request;", schedule)

    def test_drain_invokes_fifo_callbacks_without_session_lock(self) -> None:
        drain = function_body(self.source, "static void qemu_ui_drain_bh(")
        lock_at = drain.index("pthread_mutex_lock(&session_lock)")
        unlock_at = drain.index("pthread_mutex_unlock(&session_lock)", lock_at)
        callback_at = drain.index("request->callback(request->opaque)")
        self.assertLess(unlock_at, callback_at)
        self.assertIn("struct qemu_ui_request *next = request->next;", drain)
        self.assertIn("request = next;", drain)
        self.assertIn("request_tail->next = request;", self.source)

    def test_detach_rejects_new_work_and_releases_queued_ownership(self) -> None:
        detach = function_body(self.source, "void qemu_ios_ui_detach(")
        self.assertIn("session_active = false;", detach)
        self.assertIn("struct qemu_ui_request *request = qemu_ui_take_requests();", detach)
        self.assertIn("QEMUBH *bh = request_bh;", detach)
        self.assertIn("request_bh = NULL;", detach)
        self.assertIn("qemu_bh_delete(bh);", detach)
        self.assertIn("qemu_ui_free_request(request);", detach)
        schedule = function_body(self.source, "static int qemu_ui_schedule(")
        self.assertIn("if (!session_active)", schedule)

    def test_compiled_actual_queue_bodies_preserve_batch_and_reentrant_order(self) -> None:
        configured = os.environ.get("ONIOS_UI_TEST_CC")
        compiler = configured or shutil.which("gcc")
        if not compiler:
            candidate = Path("D:/OldNewiOS/tools/typecheck-bin/gcc.exe")
            compiler = str(candidate) if candidate.is_file() else None
        if not compiler:
            self.skipTest("native gcc unavailable; static controls still execute")
        with tempfile.TemporaryDirectory(prefix="onios-ui-fifo-") as directory:
            harness = Path(directory) / "ui-fifo.c"
            executable = Path(directory) / "ui-fifo.exe"
            harness.write_text(compiled_queue_harness(self.source), encoding="utf-8")
            compile_result = subprocess.run(
                [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                 str(harness), "-o", str(executable)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(compile_result.returncode, 0, compile_result.stderr)
            run_result = subprocess.run(
                [str(executable)], capture_output=True, text=True, check=False,
            )
            self.assertEqual(run_result.returncode, 0, run_result.stdout + run_result.stderr)
            self.assertIn("1,2,3,4; wakes=2; status=pass", run_result.stdout)


if __name__ == "__main__":
    unittest.main()
