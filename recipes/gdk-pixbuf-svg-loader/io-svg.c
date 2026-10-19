/* gdk-pixbuf loader module for SVG, backed by the librsvg already installed on
 * this system.  librsvg-2.so is present but was built/installed without its
 * pixbuf loader and without headers, so the small slice of its stable C API
 * that this loader needs is declared here instead of being #included.
 */
#include <stdlib.h>
#define GDK_PIXBUF_ENABLE_BACKEND 1
#include <gmodule.h>
#include <gdk-pixbuf/gdk-pixbuf.h>
#include <gdk-pixbuf/gdk-pixbuf-io.h>

typedef struct _RsvgHandle RsvgHandle;
typedef void (*RsvgSizeFunc) (gint *width, gint *height, gpointer user_data);

extern RsvgHandle *rsvg_handle_new (void);
extern gboolean    rsvg_handle_write (RsvgHandle *handle, const guchar *buf,
                                      gsize count, GError **error);
extern gboolean    rsvg_handle_close (RsvgHandle *handle, GError **error);
extern GdkPixbuf  *rsvg_handle_get_pixbuf (RsvgHandle *handle);
extern void        rsvg_handle_set_size_callback (RsvgHandle *handle,
                                                 RsvgSizeFunc size_func,
                                                 gpointer user_data,
                                                 GDestroyNotify destroy);

typedef struct {
        RsvgHandle *handle;
        GdkPixbufModuleSizeFunc     size_func;
        GdkPixbufModulePreparedFunc prepared_func;
        GdkPixbufModuleUpdatedFunc  updated_func;
        gpointer user_data;
} SvgContext;

/* librsvg calls this with the SVG's intrinsic size so the caller can ask for
 * a different one (this is how icon themes get an arbitrary pixel size). */
static void
size_prepared_cb (gint *width, gint *height, gpointer data)
{
        SvgContext *ctx = data;

        if (ctx->size_func)
                (*ctx->size_func) (width, height, ctx->user_data);
}

static gpointer
gdk_pixbuf__svg_image_begin_load (GdkPixbufModuleSizeFunc     size_func,
                                  GdkPixbufModulePreparedFunc prepared_func,
                                  GdkPixbufModuleUpdatedFunc  updated_func,
                                  gpointer                    user_data,
                                  GError                    **error)
{
        SvgContext *ctx = g_new0 (SvgContext, 1);

        ctx->size_func     = size_func;
        ctx->prepared_func = prepared_func;
        ctx->updated_func  = updated_func;
        ctx->user_data     = user_data;

        ctx->handle = rsvg_handle_new ();
        if (!ctx->handle) {
                g_set_error_literal (error, GDK_PIXBUF_ERROR,
                                     GDK_PIXBUF_ERROR_FAILED,
                                     "Cannot allocate SVG handle");
                g_free (ctx);
                return NULL;
        }

        rsvg_handle_set_size_callback (ctx->handle, size_prepared_cb, ctx, NULL);

        return ctx;
}

static gboolean
gdk_pixbuf__svg_image_load_increment (gpointer      data,
                                      const guchar *buf,
                                      guint         size,
                                      GError      **error)
{
        SvgContext *ctx = data;

        return rsvg_handle_write (ctx->handle, buf, size, error);
}

static void
svg_context_free (SvgContext *ctx)
{
        if (ctx->handle) {
                /* drop the callback before unref so it cannot fire on freed memory */
                rsvg_handle_set_size_callback (ctx->handle, NULL, NULL, NULL);
                g_object_unref (ctx->handle);
        }
        g_free (ctx);
}

static gboolean
gdk_pixbuf__svg_image_stop_load (gpointer data, GError **error)
{
        SvgContext *ctx = data;
        GdkPixbuf *pixbuf;
        gboolean result = TRUE;

        if (!rsvg_handle_close (ctx->handle, error)) {
                svg_context_free (ctx);
                return FALSE;
        }

        pixbuf = rsvg_handle_get_pixbuf (ctx->handle);
        if (pixbuf) {
                if (ctx->prepared_func)
                        (*ctx->prepared_func) (pixbuf, NULL, ctx->user_data);
                if (ctx->updated_func)
                        (*ctx->updated_func) (pixbuf, 0, 0,
                                              gdk_pixbuf_get_width (pixbuf),
                                              gdk_pixbuf_get_height (pixbuf),
                                              ctx->user_data);
                g_object_unref (pixbuf);
        } else {
                g_set_error_literal (error, GDK_PIXBUF_ERROR,
                                     GDK_PIXBUF_ERROR_FAILED,
                                     "SVG rendering produced no image");
                result = FALSE;
        }

        svg_context_free (ctx);
        return result;
}

G_MODULE_EXPORT void
fill_vtable (GdkPixbufModule *module)
{
        module->begin_load     = gdk_pixbuf__svg_image_begin_load;
        module->stop_load      = gdk_pixbuf__svg_image_stop_load;
        module->load_increment = gdk_pixbuf__svg_image_load_increment;
}

G_MODULE_EXPORT void
fill_info (GdkPixbufFormat *info)
{
        static const GdkPixbufModulePattern signature[] = {
                { (char *) " <svg",          (char *) "*    ",          100 },
                { (char *) " <!DOCTYPE svg", (char *) "*             ", 100 },
                { NULL, NULL, 0 }
        };

        static const gchar *mime_types[] = {
                "image/svg+xml",
                "image/svg",
                "image/svg-xml",
                "image/vnd.adobe.svg+xml",
                "text/xml-svg",
                "image/svg+xml-compressed",
                NULL
        };

        static const gchar *extensions[] = {
                "svg",
                "svgz",
                "svg.gz",
                NULL
        };

        info->name        = (char *) "svg";
        info->signature   = (GdkPixbufModulePattern *) signature;
        info->description = (char *) "Scalable Vector Graphics";
        info->mime_types  = (gchar **) mime_types;
        info->extensions  = (gchar **) extensions;
        info->flags       = GDK_PIXBUF_FORMAT_SCALABLE | GDK_PIXBUF_FORMAT_THREADSAFE;
        info->license     = (char *) "LGPL";
}
