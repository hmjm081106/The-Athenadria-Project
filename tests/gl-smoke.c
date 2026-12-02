/*
 * Copyright (C) 2026 The Athenadria Project (Hmjm). GPL-3.0 with attribution; see LICENSE.
 * Originally created by The Athenadria Project.
 */
/* gl-smoke - does the installed mesa actually render on this machine?
 *
 *     gcc -O1 -o gl-smoke gl-smoke.c -lEGL -lGL && ./gl-smoke
 *
 * There is no glxinfo or vulkaninfo on this system, so a mesa upgrade had no
 * way to be checked beyond "the files are there". This creates a real GL
 * context through EGL's surfaceless platform - which loads the gallium driver
 * from disk exactly as a desktop application would - and prints what the
 * driver says it is. Surfaceless rather than X11 so it needs no display and
 * can run from a script, as root, before anyone logs in.
 *
 * Exit status is what a script should read: 0 only if a context was created
 * AND glGetString returned a renderer.
 */
#include <stdio.h>
#include <string.h>
#include <EGL/egl.h>
#include <EGL/eglext.h>
#define GL_GLEXT_PROTOTYPES 1
#include <GL/gl.h>
#include <GL/glext.h>

int main(void) {
    PFNEGLGETPLATFORMDISPLAYEXTPROC getPlatformDisplay =
        (PFNEGLGETPLATFORMDISPLAYEXTPROC) eglGetProcAddress("eglGetPlatformDisplayEXT");
    if (!getPlatformDisplay) {
        fprintf(stderr, "gl-smoke: no eglGetPlatformDisplayEXT\n");
        return 2;
    }
    EGLDisplay dpy = getPlatformDisplay(EGL_PLATFORM_SURFACELESS_MESA,
                                        EGL_DEFAULT_DISPLAY, NULL);
    if (dpy == EGL_NO_DISPLAY) { fprintf(stderr, "gl-smoke: no display\n"); return 2; }

    EGLint major, minor;
    if (!eglInitialize(dpy, &major, &minor)) {
        fprintf(stderr, "gl-smoke: eglInitialize failed\n"); return 2;
    }
    if (!eglBindAPI(EGL_OPENGL_API)) {
        fprintf(stderr, "gl-smoke: no desktop GL\n"); return 2;
    }
    EGLint cfg_attr[] = { EGL_SURFACE_TYPE, EGL_PBUFFER_BIT,
                          EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT, EGL_NONE };
    EGLConfig cfg; EGLint n = 0;
    if (!eglChooseConfig(dpy, cfg_attr, &cfg, 1, &n) || n < 1) {
        fprintf(stderr, "gl-smoke: no config\n"); return 2;
    }
    EGLContext ctx = eglCreateContext(dpy, cfg, EGL_NO_CONTEXT, NULL);
    if (ctx == EGL_NO_CONTEXT) { fprintf(stderr, "gl-smoke: no context\n"); return 2; }
    if (!eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, ctx)) {
        fprintf(stderr, "gl-smoke: makeCurrent failed\n"); return 2;
    }

    const char *vendor   = (const char *) glGetString(GL_VENDOR);
    const char *renderer = (const char *) glGetString(GL_RENDERER);
    const char *version  = (const char *) glGetString(GL_VERSION);
    printf("EGL      %d.%d\n", major, minor);
    printf("vendor   %s\n", vendor   ? vendor   : "(null)");
    printf("renderer %s\n", renderer ? renderer : "(null)");
    printf("version  %s\n", version  ? version  : "(null)");

    /* Actually render, and read the result back. A context that exists but
       cannot produce a pixel has told us nothing.
     *
     * This MUST draw into an FBO, not the default framebuffer: a surfaceless
     * context has no default framebuffer, so clearing it raises
     * GL_INVALID_FRAMEBUFFER_OPERATION and the first version of this test
     * reported a perfectly working driver as broken. */
    GLuint fbo = 0, tex = 0;
    glGenTextures(1, &tex);
    glBindTexture(GL_TEXTURE_2D, tex);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, 16, 16, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    glGenFramebuffers(1, &fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex, 0);
    GLenum fbs = glCheckFramebufferStatus(GL_FRAMEBUFFER);
    if (fbs != GL_FRAMEBUFFER_COMPLETE) {
        fprintf(stderr, "gl-smoke: framebuffer incomplete (0x%x)\n", fbs);
        return 2;
    }
    glClearColor(212/255.0f, 175/255.0f, 55/255.0f, 1.0f);   /* Athenadria gold */
    glClear(GL_COLOR_BUFFER_BIT);
    glFinish();

    unsigned char px[4] = {0, 0, 0, 0};
    glReadPixels(0, 0, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, px);
    GLenum err = glGetError();
    printf("pixel    (%u %u %u) expected (212 175 55)\n", px[0], px[1], px[2]);
    printf("gl error %s\n", err == GL_NO_ERROR ? "none" : "SET");

    int pixel_ok = (px[0] == 212 && px[1] == 175 && px[2] == 55);
    if (!pixel_ok) fprintf(stderr, "gl-smoke: the driver did not render the colour asked for\n");
    return (renderer && err == GL_NO_ERROR && pixel_ok) ? 0 : 1;
}
