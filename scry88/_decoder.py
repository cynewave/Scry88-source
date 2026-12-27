"""Private Linux media helper. No media is parsed before confinement."""

import copy  # noqa: F401 - Pillow GIF seeks import this after Landlock on Python 3.12.
import ctypes as c
import errno
import math
import os
import resource
import struct
import sys
import time


def confine(binary=None):
    if sys.platform != "linux" or os.uname().machine not in {
        "x86_64",
        "aarch64",
        "riscv64",
    }:
        raise OSError("Unsupported sandbox architecture")
    libc = c.CDLL(None, use_errno=True)
    sec = c.CDLL("libseccomp.so.2")

    def check(n):
        if n < 0:
            raise OSError(c.get_errno(), "decoder restriction failed")
        return n

    check(libc.prctl(38, 1, 0, 0, 0))  # PR_SET_NO_NEW_PRIVS
    abi = check(libc.syscall(444, 0, 0, 1))
    if abi < 3:
        raise OSError("Landlock ABI 3 required")
    # Handle all filesystem rights through TRUNCATE and, where available, IOCTL_DEV.
    rights = (1 << 15) - 1
    if abi >= 5:
        rights |= 1 << 15
    rules = check(libc.syscall(444, c.byref(c.c_uint64(rights)), 8, 0))

    def permit(fd, access):
        rule = struct.pack("=Qi", access, fd)
        check(libc.syscall(445, rules, 1, rule, 0))

    if binary:
        permit(0, 4)
        for loader in (
            "/lib64/ld-linux-x86-64.so.2",
            "/lib/ld-linux-aarch64.so.1",
            "/lib/ld-linux-riscv64-lp64d.so.1",
        ):
            if os.path.isfile(loader):
                fd = os.open(loader, os.O_PATH)
                permit(fd, 5)
                os.close(fd)
        for path, access in [
            (binary, 5),
            ("/usr/lib", 12),
            ("/lib", 12),
            ("/lib64", 12),
            ("/usr/lib64", 12),
            ("/etc/ld.so.cache", 4),
        ]:
            if os.path.exists(path):
                fd = os.open(path, os.O_PATH)
                permit(fd, access)
                os.close(fd)
    check(libc.syscall(446, rules, 0))
    os.close(rules)
    sec.seccomp_init.restype = c.c_void_p
    ctx = c.c_void_p(sec.seccomp_init(0x7FFF0000))
    if not ctx:
        raise OSError("seccomp initialization failed")
    denied = "socket socketpair connect bind listen accept accept4 ptrace process_vm_readv process_vm_writev pidfd_getfd pidfd_send_signal kill tkill tgkill mount umount2 unshare setns bpf kexec_load perf_event_open io_uring_setup io_uring_enter io_uring_register open_by_handle_at userfaultfd keyctl add_key request_key shmget shmat semget msgget".split()
    # Landlock does not cover the mode, owner, dates and attributes of files.
    denied += "rt_sigqueueinfo rt_tgsigqueueinfo pidfd_open setpriority ioprio_set sched_setaffinity sched_setscheduler sched_setparam sched_setattr".split()
    denied += "chmod fchmod fchmodat fchmodat2 chown fchown lchown fchownat utime utimes futimesat utimensat utimensat_time64".split()
    denied += "setxattr lsetxattr fsetxattr setxattrat removexattr lremovexattr fremovexattr removexattrat".split()
    for name in denied:
        number = sec.seccomp_syscall_resolve_name(name.encode())
        if number != -1:
            check(sec.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, number, 0))

    # Limits of this program may still change below, those of another one may not.
    another = struct.pack("IiQQ", 0, 1, 0, 0)  # scmp_arg_cmp: argument 0 is not equal to 0
    number = sec.seccomp_syscall_resolve_name(b"prlimit64")
    check(sec.seccomp_rule_add_array(ctx, 0x50000 | errno.EPERM, number, 1, another))
    check(sec.seccomp_load(ctx))
    sec.seccomp_release(ctx)
    for what, limit in [
        (resource.RLIMIT_CORE, 0),
        (resource.RLIMIT_FSIZE, 0),
        (resource.RLIMIT_AS, 1024**3),
        (resource.RLIMIT_NOFILE, 64),
    ]:
        hard = resource.getrlimit(what)[1]
        if hard != resource.RLIM_INFINITY:
            limit = min(limit, hard)
        resource.setrlimit(what, (limit, limit))


def image(mode, formats):
    # Pillow reads camera details with its TIFF code and checks JPEGs for several pictures.
    from PIL import Image, ImageOps, MpoImagePlugin, TiffImagePlugin, WebPImagePlugin  # noqa: F401

    # Load only what JPEG, PNG, GIF and WebP need, before confinement. Others stay refused below.
    Image.preinit()
    mode, _, box = mode.partition(":")
    box = tuple(int(n) for n in box.split("x")) if box else None
    confine()
    with Image.open(sys.stdin.buffer, formats=formats) as im:
        w, h = im.size
        animated = bool(getattr(im, "is_animated", False))
        if not (
            0 < w <= 16384
            and 0 < h <= 16384
            and w * h <= (8388608 if animated else 32000000)
        ):
            raise ValueError("Image too large")
        if mode == "verify":
            im.verify()
            return
        im.draft("RGB", (2560, 2560))
        out = sys.stdout.buffer
        while True:
            start = time.monotonic()
            frame = ImageOps.exif_transpose(im) if im.getexif().get(274, 1) != 1 else im
            ratio = min(
                1,
                (960 if mode == "widget" else 4096) / max(frame.size),
                math.sqrt(
                    (518400 if mode == "widget" else 4194304)
                    / (frame.width * frame.height)
                ),
            )
            if box:
                ratio = min(
                    ratio, max(box[0] / frame.width, box[1] / frame.height)
                )
            if ratio < 1:
                frame = frame.resize(
                    tuple(max(1, math.ceil(n * ratio - 1e-6)) for n in frame.size),
                    Image.Resampling.BILINEAR,
                )
            out.write(struct.pack("!IIB", *frame.size, animated))
            for y in range(0, frame.height, 64):
                out.write(
                    frame.crop((0, y, frame.width, min(y + 64, frame.height)))
                    .convert("RGB")
                    .tobytes()
                )
            out.flush()
            if not animated:
                break
            delay = max(1 / 12, min(60, float(im.info.get("duration", 100)) / 1000))
            time.sleep(max(0, delay - (time.monotonic() - start)))
            try:
                im.seek(im.tell() + 1)
            except EOFError:
                im.seek(0)


def expendable():
    """When memory runs out, Linux should end this helper, not the program that drives the panel."""
    try:
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("500")
    except OSError:
        pass


if __name__ == "__main__":
    expendable()
    mode = sys.argv[1]
    if mode.partition(":")[0] in ("verify", "image", "widget"):
        image(mode, sys.argv[2:])
    elif mode in ("/usr/bin/ffmpeg", "/usr/bin/ffprobe"):
        confine(mode)
        os.execv(mode, sys.argv[1:])
    else:
        raise ValueError("Unknown decoder")
