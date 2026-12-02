/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
/* glx-smoke - create a real GLX context and say which vendor served it.
 *
 *     gcc -O1 -o glx-smoke glx-smoke.c -lX11 -lGL && DISPLAY=:1 ./glx-smoke
 *
 * This is the evidence behind NVIDIA_USERSPACE in lib/athenadria_system.py,
 * which drops the NVIDIA driver from a target with no NVIDIA card. Run on
 * the Vega 11 box on JD 2461339:
 *
 *     (nothing set)                      OK, radeonsi
 *     __GLX_VENDOR_LIBRARY_NAME=nvidia   BadValue, X_GLXCreateContext
 *     __GLX_VENDOR_LIBRARY_NAME=bogus    OK, radeonsi
 *     __GLX_VENDOR_LIBRARY_NAME=mesa     OK, radeonsi
 *
 * The third line is the load-bearing one: glvnd asked for a vendor that is
 * not installed and fell back cleanly. It breaks only when the library is
 * PRESENT and cannot talk to the server - which is why removing the files is
 * a fix and not a trade.
 *
 * The second line is also the whole of Minecraft's crash, reproduced without
 * Java or Prism Launcher.
 *
 * This exists to answer one question that cannot be answered by reading
 * libglvnd's source: when __GLX_VENDOR_LIBRARY_NAME names a vendor whose
 * library is NOT on the machine, does libglvnd fall back to the working
 * vendor, or does it fail the way the NVIDIA one fails on an AMD box?
 *
 * Exit 0 only if a context was created AND glGetString returned a renderer.
 */
#include <stdio.h>
#include <stdlib.h>
#include <X11/Xlib.h>
#include <GL/glx.h>

int main(void) {
    Display *dpy = XOpenDisplay(NULL);
    if (!dpy) { fprintf(stderr, "glx-smoke: no display\n"); return 2; }

    int attr[] = { GLX_RGBA, GLX_DEPTH_SIZE, 16, GLX_DOUBLEBUFFER, None };
    XVisualInfo *vi = glXChooseVisual(dpy, DefaultScreen(dpy), attr);
    if (!vi) { fprintf(stderr, "glx-smoke: no visual\n"); return 2; }

    GLXContext ctx = glXCreateContext(dpy, vi, NULL, True);
    if (!ctx) { fprintf(stderr, "glx-smoke: no context\n"); return 2; }

    /* A context needs a drawable to be made current; an unmapped 1x1 window
       is enough and never appears on screen. */
    XSetWindowAttributes swa = {0};
    swa.colormap = XCreateColormap(dpy, RootWindow(dpy, vi->screen),
                                   vi->visual, AllocNone);
    Window w = XCreateWindow(dpy, RootWindow(dpy, vi->screen), 0, 0, 1, 1, 0,
                             vi->depth, InputOutput, vi->visual,
                             CWColormap, &swa);
    if (!glXMakeCurrent(dpy, w, ctx)) {
        fprintf(stderr, "glx-smoke: makeCurrent failed\n"); return 2;
    }

    const char *vendor   = (const char *) glGetString(GL_VENDOR);
    const char *renderer = (const char *) glGetString(GL_RENDERER);
    const char *version  = (const char *) glGetString(GL_VERSION);
    printf("vendor   %s\n", vendor   ? vendor   : "(null)");
    printf("renderer %s\n", renderer ? renderer : "(null)");
    printf("version  %s\n", version  ? version  : "(null)");
    return renderer ? 0 : 1;
}
