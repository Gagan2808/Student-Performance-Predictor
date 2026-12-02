package io.github.gagan2808.studentplatform

import android.content.Context
import android.webkit.WebResourceResponse
import androidx.webkit.WebViewAssetLoader
import java.io.IOException

/**
 * Serves the website's files from inside the APK (on-phone mode) at https://appassets.androidplatform.net/,
 * a secure origin, so the web app runs exactly as it does on the server. The files are copied from
 * src/student_platform/static at build time: one frontend, no second copy in the repository.
 */
class WebAssets(private val context: Context) : WebViewAssetLoader.PathHandler {
    override fun handle(path: String): WebResourceResponse? {
        val name = path.ifEmpty { "index.html" }
        if (name.contains("..")) return null
        return try {
            WebResourceResponse(mime(name), if (mime(name).startsWith("text/") || name.endsWith(".js")) "utf-8" else null,
                context.assets.open("web/$name"))
        } catch (e: IOException) {
            null  // WebView shows its normal "not found"
        }
    }

    private fun mime(name: String) = when (name.substringAfterLast('.', "")) {
        "html" -> "text/html"; "css" -> "text/css"; "js" -> "text/javascript"; "json", "webmanifest" -> "application/json"
        "svg" -> "image/svg+xml"; "png" -> "image/png"; "jpg", "jpeg" -> "image/jpeg"; else -> "application/octet-stream"
    }

    companion object {
        const val ORIGIN = "https://appassets.androidplatform.net"
        fun loader(context: Context): WebViewAssetLoader =
            WebViewAssetLoader.Builder().setDomain("appassets.androidplatform.net").addPathHandler("/", WebAssets(context)).build()
    }
}
