"""Double-buffered present for the 320x170 KMS panel -- standalone prototype.

display.PanelDrm.present() blocks on DRM_IOCTL_MODE_DIRTYFB (~0.3 ms for a
two-row strip, ~25 ms for the whole 320x170 body), so Screen.show() cannot draw
the next frame while the panel is busy sending the current one.  This prototype
hands (buffer, box) to one worker thread and immediately moves to the other
buffer, so drawing the next frame overlaps the ioctl.

No app file is touched: FakePanel models the panel's timing and asserts the one
rule double buffering must keep -- a buffer is never written while it is being
presented.

Target interface (what a display.PanelDrm would have to provide to be wrapped):

    target.w, target.h      pixel size (320, 170)
    target.buffers          exactly two framebuffer views, index 0 and 1; each
                            view carries:
                              .mm     writable buffer, len == stride * h
                                      (bytearray or mmap; slice-assignable)
                              .base   int address of .mm, for the native
                                      packers (cz_pack*, cz_shift_buf)
                              .stride bytes per row
                              .bpp    bytes per pixel (2 on the panel)
    target.present(i, box)  send buffer i's box (x0, y0, x1, y1) to the panel,
                            blocking until the transfer completes; may raise --
                            the wrapper stores the exception for flush()/close().
    (optional) target.put(x, y, im) must write into buffer i; see the note on
    AsyncDoubleBuffer.put below.)

The wrapper's own surface, shaped for a Screen-like caller (display.Screen reads
out.mm / out.base / out.stride / out.bpp / out.w / out.h and calls
out.present(box)):

    db.mm, db.base, db.stride, db.bpp   always the CURRENT BACK buffer
    db.w, db.h, db.back                 back = the index drawn into next
    db.queue_present(box) / db.swap()   hand (back, box) to the worker, flip
    db.present(box)                     Screen-facing alias of queue_present
    db.flush()                          wait for every queued present
    db.close()                          drain, stop and join the worker
    db.pending                          presents queued but not finished
    db.inline = True                    no thread: present runs in the caller

Rules the wrapper keeps:

  * at most two presents are ever in flight (one per buffer); when both are,
    queue_present() blocks until the OLDEST finishes -- that job sits on the
    buffer the caller is about to draw into;
  * presents run FIFO on one worker, so the panel never sees out-of-order boxes;
  * a worker exception is stored (first one wins) and re-raised by flush() and
    close(); the worker keeps draining, so no path ever hangs.
"""
import ctypes
import threading
import time
from collections import deque

W, H = 320, 170
BPP = 2
STRIDE = W * BPP                       # 640 bytes per row of RGB565
SIZE = STRIDE * H                      # 108800 bytes

PER_PX = 0.00046 / 1000.0              # 0.00046 ms per pixel -> 25.02 ms full body
MIN_PRESENT = 0.15 / 1000.0            # 0.15 ms floor for a tiny strip


class View:
    """One framebuffer: the bytes plus the layout a packer needs."""
    __slots__ = ("mm", "stride", "bpp", "base")

    def __init__(self, mm, stride, bpp):
        self.mm, self.stride, self.bpp = mm, stride, bpp
        # Same trick display.Screen uses: the address of a bytearray's data is
        # valid for the buffer's life (a bytearray never relocates without a
        # resize, and we never resize one).
        self.base = ctypes.addressof(ctypes.c_char.from_buffer(mm))


class Guarded(bytearray):
    """A framebuffer bytearray that reports every Python-level write."""

    def __new__(cls, size, panel, index):
        # bytearray.__new__ ignores every argument (it makes an empty buffer), so
        # the bytes are laid down here and __init__ below is a no-op.
        self = bytearray.__new__(cls)
        bytearray.__init__(self, bytes(size))
        self._panel, self._index = panel, index
        return self

    def __init__(self, size, panel, index):
        pass                        # __new__ already made the bytes and stored the hooks

    def __setitem__(self, key, value):
        self._panel.note_write(self._index)
        super().__setitem__(key, value)


class FakePanel:
    """Two 320x170 buffers whose present() costs what DIRTYFB costs on the panel.

    present(i, box) sleeps 0.00046 ms per pixel (min 0.15 ms), sets busy = i for
    the whole transfer, records (i, box) once it completes, and asserts at the
    end that buffer i was not written while it was being presented -- every
    write is reported through note_write() by the Guarded bytearrays.  The
    violation is both recorded in .violations (for the tests) and raised, so an
    async worker surfaces it at flush().

    fail_at=n makes the n-th present() call raise RuntimeError instead (raised
    before the sleep, like an ioctl that fails at once).
    """
    def __init__(self, w=W, h=H, fail_at=None):
        self.w, self.h = w, h
        self.stride, self.bpp = w * BPP, BPP
        size = self.stride * h
        self.buf = [Guarded(size, self, 0), Guarded(size, self, 1)]
        self.buffers = [View(self.buf[0], self.stride, self.bpp),
                        View(self.buf[1], self.stride, self.bpp)]
        self.busy = None            # index being presented right now (None = idle)
        self.violations = []        # (index, t) for writes made during a present
        self.presents = []          # (i, box) for every present that COMPLETED
        self.calls = 0              # present() calls seen (failed ones included)
        self.fail_at = fail_at
        self._hit = False

    def note_write(self, index):
        """Called by Guarded before every write; flags one to the busy buffer."""
        if self.busy == index:
            self.violations.append((index, time.perf_counter()))
            self._hit = True

    def present(self, i, box):
        """Send buffer i's box now, taking as long as the panel would."""
        if i not in (0, 1):
            raise IndexError("no buffer %r" % (i,))
        if self.busy is not None:
            raise AssertionError("two presents at once: %r and %r" % (self.busy, i))
        x0, y0, x1, y1 = (max(0, int(box[0])), max(0, int(box[1])),
                          min(self.w, int(box[2])), min(self.h, int(box[3])))
        self.calls += 1
        if self.fail_at is not None and self.calls == self.fail_at:
            raise RuntimeError("FakePanel: injected present failure #%d" % self.calls)
        px = max(1, (x1 - x0) * (y1 - y0))
        self.busy, self._hit = i, False
        time.sleep(max(MIN_PRESENT, px * PER_PX))
        hit, self.busy, self._hit = self._hit, None, False
        self.presents.append((i, (x0, y0, x1, y1)))
        if hit:
            raise AssertionError("buffer %d was written while it was presented" % i)
        return px


class _Job:
    """One (buffer, box) handed to the worker; done is set when present() returns."""
    __slots__ = ("i", "box", "done")

    def __init__(self, i, box):
        self.i, self.box, self.done = i, box, False


class AsyncDoubleBuffer:
    """Wraps a panel-like target (interface in the module docstring) and draws
    into the back buffer while the worker presents the front one.

    .mm / .base / .stride / .bpp always point at the CURRENT BACK buffer, so a
    packer can keep writing between two queue_present() calls.  .base is a
    property with a setter that ignores writes: display.Screen assigns out.base
    only when it reads None first, and ours never is -- a stale address must
    never stick across a flip.

    queue_present(box) / swap(box) hand (back, box) to the worker and flip to
    the other buffer, then guarantee (by blocking on the oldest job if needed)
    that the new back buffer has no present in flight.  box=None means the whole
    frame.  inline=True runs present() in the caller instead of a thread: same
    buffer schedule, no overlap -- the A/B baseline for the tests.

    Errors: an inline present raises at the call; a worker's exception is stored
    (first one wins) and re-raised by flush() and close().  Both drain the queue
    first, and close() joins the worker, so neither can hang.

    Not thread-safe on the caller side: queue_present()/flush()/close() come
    from one thread; only the worker touches present() concurrently.
    """
    def __init__(self, target, inline=False):
        bufs = list(getattr(target, "buffers", ()) or ())
        if len(bufs) != 2:
            raise ValueError("target.buffers must hold two framebuffers, got %d" % len(bufs))
        self.target, self.buffers = target, bufs
        self.w, self.h = target.w, target.h
        self.back = 0
        self.inline = bool(inline)
        self.thread = None
        self._jobs = deque()        # in flight, oldest first
        self._cv = threading.Condition()
        self._error = None
        self._stop = False
        self._closed = False
        if not self.inline:
            self.thread = threading.Thread(target=self._work, name="async-present",
                                           daemon=True)
            self.thread.start()

    # ---------------------------------------------------------- back buffer
    @property
    def mm(self):
        return self.buffers[self.back].mm

    @property
    def stride(self):
        return self.buffers[self.back].stride

    @property
    def bpp(self):
        return self.buffers[self.back].bpp

    @property
    def base(self):
        return self.buffers[self.back].base

    @base.setter
    def base(self, value):
        pass                        # see the docstring: never let a stale address stick

    @property
    def pending(self):
        """Presents handed over but not finished (0..2, 0 in inline mode)."""
        with self._cv:
            return len(self._jobs)

    # ------------------------------------------------------------ queueing
    def queue_present(self, box=None):
        """Send the back buffer's box, move to the other buffer, return its index.

        Blocks when both buffers are in flight: the oldest job is then the one
        on the buffer this caller is about to draw into, so waiting for it keeps
        at most two presents outstanding and never writes a busy buffer.
        """
        if self._closed:
            raise ValueError("AsyncDoubleBuffer is closed")
        if box is None:
            box = (0, 0, self.w, self.h)
        i = self.back
        if self.inline:
            try:
                self.target.present(i, box)
            except BaseException as exc:
                if self._error is None:
                    self._error = exc
                raise              # inline shows the failure at the call
        else:
            with self._cv:
                self._jobs.append(_Job(i, box))
                self._cv.notify_all()
        self.back = 1 - i
        if not self.inline:
            with self._cv:
                while any(j.i == self.back and not j.done for j in self._jobs):
                    self._cv.wait()
        return self.back

    def swap(self, box=None):
        """queue_present() with the box defaulting to the whole frame."""
        return self.queue_present(box)

    def present(self, box):
        """What display.Screen calls: out.present(box) now queues instead of blocking."""
        return self.queue_present(box)

    # ------------------------------------------------------------ lifecycle
    def flush(self):
        """Wait for every queued present, then re-raise the first worker error."""
        if not self.inline:
            with self._cv:
                while self._jobs:
                    self._cv.wait()
        if self._error is not None:
            raise self._error

    def close(self):
        """Drain, stop and join the worker (idempotent), then re-raise any error."""
        if not self.inline:
            with self._cv:
                while self._jobs:
                    self._cv.wait()
                self._stop = True
                self._cv.notify_all()
            t = self.thread
            if t is not None:
                t.join()
        self._closed = True
        if self._error is not None:
            raise self._error

    # -------------------------------------------------------------- worker
    def _work(self):
        while True:
            with self._cv:
                while not self._jobs and not self._stop:
                    self._cv.wait()
                if not self._jobs:
                    return                   # stopped and drained
                job = self._jobs[0]           # FIFO: still the oldest, one worker
            try:
                self.target.present(job.i, job.box)
            except BaseException as exc:     # store it; the worker must go on
                with self._cv:
                    if self._error is None:
                        self._error = exc
            finally:
                with self._cv:
                    job.done = True
                    self._jobs.popleft()
                    self._cv.notify_all()    # wakes flush(), queue_present(), close()
