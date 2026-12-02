package io.github.gagan2808.studentplatform

import android.content.Context
import android.webkit.CookieManager
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.TimeUnit

/**
 * Checks for new announcements / app versions about every 15 minutes (Android's minimum), using the
 * student's own login session, and shows each new message once as a system notification.
 * No third-party push service is involved; it talks only to the school's own server.
 */
class NotificationWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        if (ServerConfig.mode(applicationContext) != ServerConfig.MODE_SERVER) return Result.success()
        val origin = ServerConfig.get(applicationContext) ?: return Result.success()
        val cookies = CookieManager.getInstance().getCookie(origin) ?: return Result.success()  // not logged in
        val conn = URL("$origin/api/notifications/unread-count").openConnection() as HttpURLConnection
        return try {
            conn.connectTimeout = 15_000
            conn.readTimeout = 15_000
            conn.setRequestProperty("Cookie", cookies)
            conn.setRequestProperty("User-Agent", "StudentPlatformAndroid/${BuildConfig.VERSION_NAME}")
            if (conn.responseCode != 200) return Result.success()  // logged out or server busy: try next time
            val json = JSONObject(conn.inputStream.bufferedReader().readText())
            val latest = json.optJSONObject("latest") ?: return Result.success()
            val id = latest.optInt("id")
            val prefs = applicationContext.getSharedPreferences("notifications", Context.MODE_PRIVATE)
            if (json.optInt("unread") > 0 && id > prefs.getInt("last_notified_id", 0)) {
                Notifications.show(applicationContext, id, latest.optString("title"), latest.optString("body"))
                prefs.edit().putInt("last_notified_id", id).apply()
            }
            Result.success()
        } catch (e: Exception) {
            Result.retry()
        } finally {
            conn.disconnect()
        }
    }

    companion object {
        fun schedule(context: Context) {
            val request = PeriodicWorkRequestBuilder<NotificationWorker>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork("notifications", ExistingPeriodicWorkPolicy.KEEP, request)
        }
    }
}
