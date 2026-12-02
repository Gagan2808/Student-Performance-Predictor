package io.github.gagan2808.studentplatform

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * Asks the platform whether a newer Android version is published. If so, the student chooses to download it;
 * Android itself then verifies the update is signed with the same key before installing (never silent).
 */
object UpdateChecker {
    fun check(activity: Activity, origin: String) = thread {
        val current = BuildConfig.VERSION_NAME.substringBefore('-')
        val result = runCatching {
            val conn = URL("$origin/api/apps/latest?platform=android&current=$current").openConnection() as HttpURLConnection
            conn.connectTimeout = 10_000
            conn.readTimeout = 10_000
            try { JSONObject(conn.inputStream.bufferedReader().readText()) } finally { conn.disconnect() }
        }.getOrNull() ?: return@thread
        if (!result.optBoolean("update_available")) return@thread
        val latest = result.getJSONObject("latest")
        val prefs = activity.getSharedPreferences("updates", Activity.MODE_PRIVATE)
        val version = latest.optString("version")
        if (prefs.getString("dismissed", null) == version) return@thread  // asked already; the download page still offers it
        val url = origin + latest.optString("download_url")
        activity.runOnUiThread {
            if (activity.isFinishing) return@runOnUiThread
            AlertDialog.Builder(activity)
                .setTitle(R.string.update_title)
                .setMessage("Version $version is available (you have $current).\n\n${latest.optString("notes").take(400)}")
                .setPositiveButton(R.string.update_download) { _, _ ->
                    try {
                        activity.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                    } catch (e: ActivityNotFoundException) {
                        Toast.makeText(activity, "Open $url in a web browser to download the update.", Toast.LENGTH_LONG).show()
                    }
                }
                .setNegativeButton(R.string.later) { _, _ -> prefs.edit().putString("dismissed", version).apply() }
                .show()
        }
    }
}
