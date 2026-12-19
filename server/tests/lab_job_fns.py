"""Job functions for test_lab_jobs: importable by name in a spawned worker process."""
import os
import time


def add(a, b):
    return {'sum': a + b}


def boom():
    raise ValueError('bad parameters')


def not_json():
    return {1, 2}


def pid_after(seconds):
    time.sleep(seconds)
    return {'pid': os.getpid(), 'nice': os.nice(0)}


def crash_once(marker):
    """Kill the worker process the first time (as the OOM killer would), succeed on the retry."""
    if not os.path.exists(marker):
        with open(marker, 'w') as f:
            f.write('crashed')
        os._exit(3)
    return {'ok': True, 'pid': os.getpid()}
