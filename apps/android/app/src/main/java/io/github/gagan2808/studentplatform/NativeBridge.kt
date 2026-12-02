package io.github.gagan2808.studentplatform

import android.content.ContentValues
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.util.Base64
import android.webkit.JavascriptInterface
import android.widget.Toast
import java.io.File

/**
 * Methods the web app may call as `window.StudentPlatformNative`. Every call first checks that the page
 * currently shown belongs to the configured server, so no other website can use them.
 */
class NativeBridge(private val activity: MainActivity) {
    private fun allowed(): Boolean = activity.currentPageIsTrusted

    @JavascriptInterface
    fun appVersion(): String = BuildConfig.VERSION_NAME

    /** True when the app runs on its own (on-phone mode) instead of talking to a school server. */
    @JavascriptInterface
    fun isLocal(): Boolean = allowed() && activity.phoneMode

    /** On-phone mode: the website's API calls, answered inside the app. Returns {"status": .., "body": {..}}. */
    @JavascriptInterface
    fun localApi(method: String, path: String, body: String): String {
        if (!allowed() || !activity.phoneMode) return """{"status":403,"body":{"detail":"Not available."}}"""
        return activity.localApi.handle(method, path, body).toString()
    }

    @JavascriptInterface
    fun notificationPermission(): String = when {
        !allowed() -> "denied"
        Notifications.permitted(activity) -> "granted"
        activity.notificationPermissionDenied -> "denied"
        else -> "default"
    }

    @JavascriptInterface
    fun requestNotificationPermission() {
        if (allowed()) activity.runOnUiThread { activity.requestNotificationPermission() }
    }

    @JavascriptInterface
    fun notify(title: String, body: String) {
        if (allowed()) Notifications.show(activity, (System.currentTimeMillis() % Int.MAX_VALUE).toInt(), title, body)
    }

    /** Saves a file the web app generated (e.g. predictions.csv) into the phone's Downloads folder. */
    @JavascriptInterface
    fun saveFile(name: String, mimeType: String, base64: String) {
        if (!allowed()) return
        val safeName = name.replace(Regex("[^A-Za-z0-9._ -]"), "_").take(80).ifBlank { "download" }
        val ok = runCatching {
            val bytes = Base64.decode(base64, Base64.DEFAULT)
            if (bytes.size > 50 * 1024 * 1024) error("too large")
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                val values = ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, safeName)
                    put(MediaStore.Downloads.MIME_TYPE, mimeType.ifBlank { "application/octet-stream" })
                }
                val uri = activity.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: error("no uri")
                activity.contentResolver.openOutputStream(uri)!!.use { it.write(bytes) }
            } else {
                val dir = activity.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: error("no storage")
                File(dir, safeName).writeBytes(bytes)
            }
        }.isSuccess
        activity.runOnUiThread {
            Toast.makeText(activity, if (ok) activity.getString(R.string.file_saved, safeName) else activity.getString(R.string.file_save_failed),
                Toast.LENGTH_LONG).show()
        }
    }

    @JavascriptInterface
    fun changeServer() {
        if (allowed()) activity.runOnUiThread { activity.openSetup() }
    }
}
