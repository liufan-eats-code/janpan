#!/usr/bin/env python3
"""
R17 (OPPO Reno, sdm670, 4.9.337) nova 模式 SUSFS reject 收尾修复，幂等。
1) 补回 fs/namespace.c 被 reject 的 hunk 1（susfs_def.h include + SUS_MOUNT extern / CL_COPY_MNT_NS）
2) 含 <trace/foo.h> 且本地存在 trace/foo.h 的目录补 ccflags-y += -I$(src)
3) include/linux/bits.h 缺失时补 shim（4.9 内核没这个头）
4) 清理 .rej
用法: python3 fix_nova_after_susfs.py <内核源码根目录>
"""
import glob
import os
import re
import sys

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
os.chdir(ROOT)


def log(*a):
    print("  [NOVA-FIX]", *a)


NS_INC = "\n".join([
    "#ifdef CONFIG_KSU_SUSFS",
    "#include <linux/susfs_def.h>",
    "#endif // #ifdef CONFIG_KSU_SUSFS",
])

NS_BLOCK = "\n".join([
    "",
    "#ifdef CONFIG_KSU_SUSFS_SUS_MOUNT",
    "extern bool susfs_is_current_ksu_domain(void);",
    "extern struct static_key_true susfs_is_sdcard_android_data_not_decrypted;",
    "",
    "#define CL_COPY_MNT_NS BIT(25) /* used by copy_mnt_ns() */",
    "",
    "#endif // #ifdef CONFIG_KSU_SUSFS_SUS_MOUNT",
])


def rd(p):
    return open(p, encoding="utf-8", errors="replace").read()


def wr(p, t):
    open(p, "w", encoding="utf-8").write(t)


def insert_after(path, anchor, block):
    lines = rd(path).split("\n")
    for i, l in enumerate(lines):
        if l.strip() == anchor:
            lines[i + 1:i + 1] = block.split("\n")
            wr(path, "\n".join(lines))
            return True
    return False


def fix_namespace():
    p = "fs/namespace.c"
    if not os.path.exists(p):
        log("[!] fs/namespace.c 不存在")
        return
    txt = rd(p)
    if "susfs_def.h" not in txt:
        if insert_after(p, "#include <linux/task_work.h>", NS_INC):
            log("fs/namespace.c: +susfs_def.h include")
        else:
            log("[!] task_work.h 锚点未命中")
        txt = rd(p)
    if "extern bool susfs_is_current_ksu_domain" not in txt:
        if insert_after(p, '#include "internal.h"', NS_BLOCK):
            log("fs/namespace.c: +SUS_MOUNT extern 块")
        else:
            log("[!] internal.h 锚点未命中")
    txt = rd(p)
    log("namespace.c 校验: susfs_def=%d define_CL_COPY=%d extern=%d" % (
        txt.count("susfs_def.h"),
        txt.count("#define CL_COPY_MNT_NS"),
        txt.count("extern bool susfs_is_current_ksu_domain")))


TRACE_RE = re.compile(r"#\s*include\s*<trace/([A-Za-z0-9_.-]+)>")


def fix_trace_headers():
    dirs = set()
    for dp, dns, fns in os.walk("."):
        dns[:] = [d for d in dns if d not in (".git", "Documentation", "tools", "scripts")]
        for fn in fns:
            if not fn.endswith(".c"):
                continue
            try:
                txt = rd(os.path.join(dp, fn))
            except Exception:
                continue
            for m in TRACE_RE.finditer(txt):
                if os.path.exists(os.path.join(dp, "trace", m.group(1))):
                    dirs.add(dp)
    for dp in sorted(dirs):
        mk = os.path.join(dp, "Makefile")
        if not os.path.exists(mk):
            continue
        t = rd(mk)
        if "-I$(src)" in t:
            continue
        wr(mk, t.rstrip("\n") + "\nccflags-y += -I$(src)\n")
        log("ccflags -I$(src) ->", dp)


def shim_bits_h():
    p = "include/linux/bits.h"
    if os.path.exists(p):
        return
    wr(p, "#ifndef __LINUX_BITS_H\n#define __LINUX_BITS_H\n#include <linux/bitops.h>\n#endif\n")
    log("include/linux/bits.h shim created")


def clean_rej():
    n = 0
    for f in glob.glob("**/*.rej", recursive=True):
        try:
            os.remove(f)
            n += 1
        except Exception:
            pass
    log("rm .rej:", n)


def main():
    print("[*] fix_nova_after_susfs.py ->", ROOT)
    fix_namespace()
    fix_trace_headers()
    shim_bits_h()
    clean_rej()
    print("[*] 完成")


if __name__ == "__main__":
    main()
