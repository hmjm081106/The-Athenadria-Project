#!/usr/bin/env python3
"""Stage NVIDIA's user-space from the unpacked .run, by its own manifest.

    stage.py NVIDIA-DIR STAGE-DIR

Each line of .manifest names a file, its mode, its type and (for some) a
subfolder and a link target. The type says where it goes. What is left out
is left out on purpose:

  GLVND_LIB / GLVND_SYMLINK, EGL_CLIENT_*, GLX_CLIENT_*, OPENCL_WRAPPER_*
      libGL/libEGL/libGLX/libOpenGL/libOpenCL themselves: the dispatch
      libraries belong to the system (libglvnd, ocl-icd). NVIDIA's copies
      over them is how a GLX application crashed here once.
  KERNEL_MODULE_SRC, DKMS_CONF        the kernel side is nvidia-src's (open)
  FIRMWARE                            staged by the recipe itself (gsp_*.bin)
  SYSTEMD_*                           no systemd: the Vesta sleep hook instead
  INSTALLER_*, INTERNAL_UTILITY_*, UTILITY_BIN_SYMLINK, SANDBOXUTILS_*
                                      nvidia-installer and its helpers
  VULKANSC_ICD_JSON                   Vulkan SC (safety-critical) only
  COMPAT32 entries                    Athenadria has no 32-bit libraries
  libnvidia-gtk2                      GTK 2 is not on Athenadria
  libnvidia-pkcs11*                   data-centre confidential computing;
                                      wants OpenSSL 1.1/3 (Athenadria has 4)
"""
import os, shutil, stat, sys

src, stage = sys.argv[1], sys.argv[2]
LIB = "/usr/lib"
DEST = {
    "OPENGL_LIB": LIB, "OPENGL_SYMLINK": LIB, "TLS_LIB": LIB,
    "UTILITY_LIB": LIB, "UTILITY_LIB_SYMLINK": LIB,
    "CUDA_LIB": LIB, "CUDA_SYMLINK": LIB,
    "NVCUVID_LIB": LIB, "NVCUVID_LIB_SYMLINK": LIB,
    "ENCODEAPI_LIB": LIB, "ENCODEAPI_LIB_SYMLINK": LIB,
    "OPENCL_LIB": LIB, "OPENCL_LIB_SYMLINK": LIB,
    "VDPAU_LIB": LIB, "VDPAU_SYMLINK": LIB,                       # + vdpau/
    "GBM_BACKEND_LIB_SYMLINK": LIB + "/gbm",
    "XMODULE_SHARED_LIB": LIB + "/xorg/modules",                  # + drivers/
    "GLX_MODULE_SHARED_LIB": LIB + "/xorg/modules",               # + extensions
    "GLX_MODULE_SYMLINK": LIB + "/xorg/modules",                  # + extensions/
    "XORG_OUTPUTCLASS_CONFIG": "/usr/share/X11/xorg.conf.d",
    "VULKAN_ICD_JSON": "/usr/share/vulkan",          # + icd.d/ or implicit_layer.d/
    "GLVND_EGL_ICD_JSON": "/usr/share/glvnd/egl_vendor.d",
    "EGL_EXTERNAL_PLATFORM_JSON": "/usr/share/egl/egl_external_platform.d",
    "CUDA_ICD": "/etc/OpenCL/vendors",
    "APPLICATION_PROFILE": "/usr/share/nvidia",
    "OPENGL_DATA": "/usr/share/nvidia",
    "UTILITY_BINARY": "/usr/bin",
    "NVIDIA_MODPROBE": "/usr/bin",
    "WINE_LIB": LIB + "/nvidia/wine",
    "MANPAGE": "/usr/share/man",                    # + man1/
    "NVIDIA_MODPROBE_MANPAGE": "/usr/share/man",
    "DOT_DESKTOP": "/usr/share/applications",
    "ICON": "/usr/share/icons/hicolor",             # + 128x128/apps/
}
SKIP_NAMES = ("libnvidia-gtk2", "libnvidia-pkcs11")
version = open(os.path.join(src, ".manifest")).read().splitlines()[1].strip()
staged = links = 0

for line in open(os.path.join(src, ".manifest")).read().splitlines()[8:]:
    f = line.split()
    if len(f) < 3:
        continue
    name, mode, kind, rest = f[0], f[1], f[2], f[3:]
    rest = [r for r in rest if not r.startswith("MODULE:")]
    if kind not in DEST or "COMPAT32" in rest or name.startswith("./32/") \
       or any(s in name for s in SKIP_NAMES):
        continue
    rest = [r for r in rest if r not in ("NATIVE",) and not r.startswith("INHERIT_PATH_DEPTH")]
    base = DEST[kind]
    sub = ""
    target = None
    if kind.endswith("SYMLINK"):
        target = rest[-1] if rest else None
        rest = rest[:-1]
    for r in rest:
        if r == "/":
            continue
        if r.startswith("/"):            # an absolute place (nvidia-pcc: /usr/bin)
            base = r.rstrip("/")
        elif kind == "DOT_DESKTOP":
            pass                         # (its subfolder is the installer's own)
        elif r.endswith("/") or kind == "GLX_MODULE_SHARED_LIB":
            sub = r
    dest_dir = os.path.join(stage + base, sub)
    os.makedirs(dest_dir, exist_ok=True)
    leaf = os.path.basename(name)
    if kind == "XORG_OUTPUTCLASS_CONFIG":
        leaf = "10-" + leaf
    dest = os.path.join(dest_dir, leaf)
    if target is not None:
        if kind == "GBM_BACKEND_LIB_SYMLINK":
            target = "../" + target            # gbm/ is one below the library
        if os.path.lexists(dest):
            os.unlink(dest)
        os.symlink(target, dest)
        links += 1
        continue
    shutil.copy2(os.path.join(src, name), dest)
    os.chmod(dest, int(mode, 8) if mode != "0000" else 0o644)
    staged += 1

# The settings application's launcher names its program by a placeholder
desk = stage + "/usr/share/applications/nvidia-settings.desktop"
if os.path.exists(desk):
    t = open(desk).read().replace("__UTILS_PATH__", "/usr/bin").replace("__PIXMAP_PATH__",
                                                                       "/usr/share/icons/hicolor/128x128/apps")
    open(desk, "w").write(t)
print(f"nvidia-driver {version}: {staged} files, {links} links staged")
