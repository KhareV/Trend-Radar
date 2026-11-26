"""Fixed process-wide worker ceilings; timed-out work retains its slot until done.

There is no unbounded executor queue. Python cannot kill a running thread, so a
timeout abandons its isolated result and admission fails closed while slots are
occupied. Accepted source services remain read-only and use database timeouts.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore


class WorkerCapacity(ValueError):
    pass


class BoundedWorkers:
    def __init__(self, maximum: int, name: str):
        self._slots = BoundedSemaphore(maximum)
        self._pool = ThreadPoolExecutor(max_workers=maximum, thread_name_prefix=name)

    def submit(self, function, *args):
        if not self._slots.acquire(blocking=False):
            raise WorkerCapacity("WORKER_CAPACITY_EXHAUSTED")
        try:
            future = self._pool.submit(function, *args)
        except BaseException:
            self._slots.release()
            raise
        future.add_done_callback(lambda _: self._slots.release())
        return future


TOOL_WORKERS = BoundedWorkers(2, "p19-tool")
PROVIDER_WORKERS = BoundedWorkers(2, "p19-provider")
