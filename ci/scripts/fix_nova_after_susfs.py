#!/usr/bin/env python3
"""
R17 (OPPO Reno, sdm670, 4.9.337) nova 模式 SUSFS + vendor 树收尾修复，幂等。
用法: python3 fix_nova_after_susfs.py <内核源码根目录>
1) fs/namespace.c 补回被 reject 的 SUSFS hunk 1（susfs_def.h include + SUS_MOUNT extern / CL_COPY_MNT_NS）
2) fs/proc/cmdline.c 重写为 SUSFS 集成版（patch --fuzz 把它插坏）
3) 扫描裸名/<trace/x.h> include，同目录或 trace/ 下存在该头就给该目录 Makefile 补 ccflags-y += -I$(src)
4) kernel/uifirst：drop workqueue.o（与 include/linux/uifirst 头 stub 重定义），补 -I$(src)
5) techpack/audio/asoc/codecs 补 -Wno-unused-variable（wcd-mbhc-v2.c 未使用变量）
6) include/linux/bits.h shim + 清 .rej
"""
import glob
import os
import re
import sys

ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
os.chdir(ROOT)
SKIP = (".git", "Documentation", "tools", "scripts")


def log(*a):
    print("  [NOVA-FIX]", *a)


def rd(p):
    return open(p, encoding="utf-8", errors="replace").read()


def wr(p, t):
    open(p, "w", encoding="utf-8").write(t)


def insert_after(path, anchor, block):
    lines = rd(path).split("\n")
    for i, l in enumerate(lines):
        if l.strip() == anchor.strip():
            lines[i + 1:i + 1] = block.split("\n")
            wr(path, "\n".join(lines))
            return True
    return False


# ---------------- 1) fs/namespace.c ----------------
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
    log("namespace.c 校验: susfs_def=%d CL_COPY=%d extern=%d" % (
        txt.count("susfs_def.h"), txt.count("#define CL_COPY_MNT_NS"),
        txt.count("extern bool susfs_is_current_ksu_domain")))


# ---------------- 2) fs/proc/cmdline.c ----------------
CMDLINE_C = r'''#include <linux/fs.h>
#include <linux/init.h>
#include <linux/proc_fs.h>
#include <linux/seq_file.h>
#ifdef CONFIG_KSU_SUSFS_SPOOF_CMDLINE_OR_BOOTCONFIG
#include <linux/jump_label.h>
extern struct static_key_false susfs_is_fake_cmdline_or_bootconfig_buffer_set;
extern void susfs_spoof_cmdline_or_bootconfig(struct seq_file *m);
#endif

static int cmdline_proc_show(struct seq_file *m, void *v)
{
#ifdef CONFIG_KSU_SUSFS_SPOOF_CMDLINE_OR_BOOTCONFIG
	if (static_branch_likely(&susfs_is_fake_cmdline_or_bootconfig_buffer_set)) {
		susfs_spoof_cmdline_or_bootconfig(m);
		seq_putc(m, '\n');
		return 0;
	}
#endif
	seq_printf(m, "%s\n", saved_command_line);
	return 0;
}

static int cmdline_proc_open(struct inode *inode, struct file *file)
{
	return single_open(file, cmdline_proc_show, NULL);
}

static const struct file_operations cmdline_proc_fops = {
	.open		= cmdline_proc_open,
	.read		= seq_read,
	.llseek		= seq_lseek,
	.release	= single_release,
};

static int __init proc_cmdline_init(void)
{
	proc_create("cmdline", 0, NULL, &cmdline_proc_fops);
	return 0;
}
fs_initcall(proc_cmdline_init);
'''


def fix_cmdline():
    p = "fs/proc/cmdline.c"
    wr(p, CMDLINE_C)
    log("fs/proc/cmdline.c 已重写为 SUSFS 集成版")


# ---------------- 3) 裸名 include -> -I$(src) ----------------
INC_RE = re.compile(r'^\s*#\s*include\s+[<"]([^>"]+)[>"]', re.M)


def scan_dirs():
    need = {}
    for dp, dns, fns in os.walk("."):
        dns[:] = [d for d in dns if d not in SKIP]
        for fn in fns:
            if not fn.endswith((".c", ".h")):
                continue
            try:
                txt = rd(os.path.join(dp, fn))
            except Exception:
                continue
            for m in INC_RE.finditer(txt):
                h = m.group(1)
                base = h.split("/")[-1]
                if (os.path.exists(os.path.join(dp, base)) or
                        os.path.exists(os.path.join(dp, "trace", base))):
                    need.setdefault(dp, set()).add(h)
    return need


def add_flag(dp, flag):
    # kbuild Makefile 末尾常有续行反斜杠，标志必须前置插入
    for name in ("Makefile", "Kbuild"):
        mk = os.path.join(dp, name)
        if not os.path.exists(mk):
            continue
        t = rd(mk)
        if re.search(r"-I\$\(src\)|-I\$\(srctree\)", t) and flag.startswith("-I"):
            return None
        if flag in t:
            return None
        wr(mk, "ccflags-y += " + flag + "\n" + t)
        return name
    return None


def fix_local_includes():
    need = scan_dirs()
    n = 0
    for dp in sorted(need):
        if add_flag(dp, "-I$(src)"):
            n += 1
            log("ccflags -I$(src) ->", dp, "(%d 个头)" % len(need[dp]))
    log("补 -I$(src) 目录数:", n, "/ 命中目录", len(need))


# ---------------- 4) kernel/uifirst ----------------
def fix_uifirst():
    mk = os.path.join("kernel", "uifirst", "Makefile")
    if not os.path.exists(mk):
        log("[!] kernel/uifirst/Makefile 不存在")
        return
    lines = rd(mk).split("\n")
    keep = [l for l in lines if "uifirst_sched_workqueue.o" not in l]
    if len(keep) != len(lines):
        log("kernel/uifirst: 移除 uifirst_sched_workqueue.o")
    t = "\n".join(keep).rstrip("\n")
    if "-I$(src)" not in t:
        t += "\nccflags-y += -I$(src)"
    wr(mk, t + "\n")
    log("kernel/uifirst/Makefile ->", " | ".join(x for x in t.split("\n") if x.strip())[:300])


# ---------------- 5) techpack Werror 压掉 ----------------
def fix_techpack():
    p = os.path.join("techpack", "audio", "asoc", "codecs", "wcd-mbhc-v2.c")
    if not os.path.exists(p):
        log("[!] wcd-mbhc-v2.c 不存在")
        return
    t = rd(p)
    if "(void)is_pa_on;" in t:
        return
    m = re.search(r"([ \t]*bool is_pa_on = false;\n[ \t]*u8 fsm_en = 0;\n)", t)
    if not m:
        log("[!] wcd-mbhc-v2.c 变量声明锚点未命中")
        return
    t = t[:m.end()] + "\t(void)is_pa_on;\n\t(void)fsm_en;\n" + t[m.end():]
    wr(p, t)
    log("wcd-mbhc-v2.c: +(void)is_pa_on / (void)fsm_en")


def fix_makefile_build():
    # 全局兜底：每目录编译时把自身目录/自身 include/trace 加进搜索路径
    # （vendor 树大量 <foo.h> / <function/bar.h> / <trace/baz.h> 裸名 include，且子 Makefile 常用 ccflags-y := 覆盖）
    p = os.path.join("scripts", "Makefile.build")
    if not os.path.exists(p):
        log("[!] scripts/Makefile.build 不存在")
        return
    t = rd(p)
    mark = "# [NOVA-FIX] per-dir self include"
    if mark in t:
        return
    lines = t.split("\n")
    for i, l in enumerate(lines):
        if l.strip() == "include $(kbuild-file)":
            lines[i + 1:i + 1] = [mark,
                "ccflags-y += -I$(src) -I$(src)/include -I$(src)/trace -I$(src)/inc"]
            wr(p, "\n".join(lines))
            log("scripts/Makefile.build: +per-dir -I$(src) ...")
            return
    log("[!] scripts/Makefile.build 锚点未命中")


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



# ---------------- 6) OPPO/oplus 缺失符号垫片 (链接期 undefined reference) ----------------
CI_NOVA = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "nova"))
PROJ_HDR = "#include <soc/oplus/system/oplus_project.h>"


def install_oplus_shim():
    dst_dir = os.path.join("drivers", "soc", "oplus")
    if not os.path.isdir(dst_dir):
        log("[!] drivers/soc/oplus 不存在")
        return
    mk = os.path.join(dst_dir, "Makefile")
    src_c = os.path.join(CI_NOVA, "oplus_project_qcom.c")
    src_shim = os.path.join(CI_NOVA, "oplus_r17_shim.c")
    if os.path.exists(src_c):
        t = rd(src_c)
        head = t.split(PROJ_HDR)[0]
        if "CONFIG_OPLUS_SYSTEM_KERNEL_QCOM" not in head:
            t = "#ifndef CONFIG_OPLUS_SYSTEM_KERNEL_QCOM\n#define CONFIG_OPLUS_SYSTEM_KERNEL_QCOM 1\n#endif\n" + t
        wr(os.path.join(dst_dir, "oplus_project.c"), t)
        log("drivers/soc/oplus/oplus_project.c <- ci/nova/oplus_project_qcom.c (%d bytes)" % len(t))
    else:
        log("[!] ci/nova/oplus_project_qcom.c 缺失")
    if os.path.exists(src_shim):
        wr(os.path.join(dst_dir, "oplus_r17_shim.c"), rd(src_shim))
        log("drivers/soc/oplus/oplus_r17_shim.c installed")
    else:
        log("[!] ci/nova/oplus_r17_shim.c 缺失")
    t = rd(mk)
    add = []
    for o in ("oplus_project.o", "oplus_r17_shim.o"):
        if o not in t:
            add.append("obj-y     +=  " + o)
    if add:
        wr(mk, t.rstrip("\n") + "\n" + "\n".join(add) + "\n")
        log("drivers/soc/oplus/Makefile += " + " ".join(x.split()[-1] for x in add))
    log("oplus Makefile 末尾:", " | ".join([x for x in rd(mk).split("\n") if x.strip()][-4:]))


def main():
    print("[*] fix_nova_after_susfs.py v5 ->", ROOT)
    fix_namespace()
    fix_cmdline()
    fix_local_includes()
    fix_makefile_build()
    fix_uifirst()
    fix_techpack()
    shim_bits_h()
    install_oplus_shim()
    clean_rej()
    print("[*] 完成")


if __name__ == "__main__":
    main()
