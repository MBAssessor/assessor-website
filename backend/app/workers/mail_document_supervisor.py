"""Own the mail and document children inside assessor-imap-poller.

No new service, model download, authority grant or automatic Apply. The existing
document worker owns bounded model batches and PostgreSQL advisory locks.
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import threading
import time


class Child:
    def __init__(self, name, command, *, spawn=subprocess.Popen):
        self.name, self.command, self.spawn = name, command, spawn
        self.process = None
        self.failures = 0
        self.next_start = 0.0

    def tick(self, now):
        if self.process is not None:
            code = self.process.poll()
            if code is None:
                return
            self.failures = min(self.failures + 1, 6)
            self.next_start = now + min(60, 2 ** self.failures)
            print(json.dumps({'component': self.name, 'event': 'child_exited',
                              'exit_code': code, 'retry_seconds': self.next_start - now}), flush=True)
            self.process = None
        if now >= self.next_start:
            # Inherit the unit environment in memory; never serialize it or use
            # shell commands/credentials in argv. systemd owns the whole cgroup.
            try:
                self.process = self.spawn(self.command, stdin=subprocess.DEVNULL)
            except OSError:
                self.failures = min(self.failures + 1, 6)
                self.next_start = now + min(60, 2 ** self.failures)
                print(json.dumps({'component': self.name, 'event': 'child_spawn_failed',
                                  'retry_seconds': self.next_start - now}), flush=True)
                return
            print(json.dumps({'component': self.name, 'event': 'child_started',
                              'pid': self.process.pid}), flush=True)

    def request_stop(self):
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.terminate()
            except ProcessLookupError:
                pass  # The exact child exited between poll and SIGTERM.

    def wait(self, timeout):
        if self.process is None:
            return
        try:
            self.process.wait(timeout=max(0.1, timeout))
        except subprocess.TimeoutExpired:
            # Only the exact child created here. Its model uses PDEATHSIG;
            # systemd KillMode=mixed also covers final cgroup cleanup.
            self.process.kill()
            self.process.wait(timeout=10)


def commands(sleep_seconds):
    if type(sleep_seconds) is not int or not 1 <= sleep_seconds <= 300:
        raise ValueError('mail_poll_interval_invalid')
    return {
        'mail': [sys.executable, '-B', '-m', 'app.workers.imap_poller',
                 '--sleep-seconds', str(sleep_seconds)],
        'documents': [sys.executable, '-B', '-m', 'app.workers.document_processing'],
    }


def main(sleep_seconds=30):
    if os.name != 'posix':
        raise RuntimeError('supervisor_requires_linux_runtime')
    # A model outage must never stop mail receipt. Check the role only for its
    # independent document child, retaining the existing mail worker throughout.
    from app.domain.document_register.local_ai_runtime import model_role_status
    stop = threading.Event()
    previous = {}
    for signum in (signal.SIGTERM, signal.SIGINT):
        previous[signum] = signal.signal(signum, lambda *_: stop.set())
    children = [Child(name, command) for name, command in commands(sleep_seconds).items()]
    previous_ready = None
    try:
        while not stop.is_set():
            now = time.monotonic()
            enabled = os.getenv('D2_DOCUMENT_JOBS_ENABLED', '').lower() in {'true', '1'}
            ready = enabled and model_role_status('document_assessment')['ready']
            if ready != previous_ready:
                print(json.dumps({'component': 'documents', 'event': 'model_configuration', 'ready': ready}), flush=True)
                previous_ready = ready
            for child in children:
                if child.name == 'documents' and not ready:
                    child.request_stop()
                    continue
                child.tick(now)
            stop.wait(1)
    finally:
        for child in children:
            child.request_stop()
        deadline = time.monotonic() + 180
        for child in children:
            child.wait(deadline - time.monotonic())
        for signum, handler in previous.items():
            signal.signal(signum, handler)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--mail-sleep-seconds', type=int,
                        default=int(os.getenv('IMAP_POLL_INTERVAL_SECONDS', '30')))
    main(parser.parse_args().mail_sleep_seconds)
