package io.github.gagan2808.studentplatform

import android.content.Context
import android.net.Uri
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** Where the Student Platform backend lives. One backend serves the website and every app. */
object ServerConfig {
    private const val PREFS = "student_platform"
    private const val KEY_URL = "server_url"
    private const val KEY_MODE = "mode"
    const val MODE_PHONE = "phone"    // everything runs inside the app, no server needed
    const val MODE_SERVER = "server"  // connected to the school's Student Platform

    /** null = not chosen yet (the setup screen asks). */
    fun mode(context: Context): String? =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_MODE, null)
            ?: if (BuildConfig.DEFAULT_SERVER_URL.isNotBlank()) MODE_SERVER else null

    fun usePhone(context: Context) =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(KEY_MODE, MODE_PHONE).apply()

    fun get(context: Context): String? {
        val saved = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY_URL, null)
        return saved ?: BuildConfig.DEFAULT_SERVER_URL.ifBlank { null }
    }

    fun save(context: Context, url: String) =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(KEY_URL, url).putString(KEY_MODE, MODE_SERVER).apply()

    fun clear(context: Context) =
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().remove(KEY_URL).remove(KEY_MODE).apply()

    /** Turns what the student typed into a clean origin like https://students.school.org, or explains why not. */
    fun normalize(input: String): Result<String> {
        var text = input.trim().trimEnd('/')
        if (text.isEmpty()) return Result.failure(IllegalArgumentException("Enter your school's platform address."))
        if (!text.startsWith("http://") && !text.startsWith("https://")) text = "https://$text"
        val uri = Uri.parse(text)
        if (uri.host.isNullOrBlank()) return Result.failure(IllegalArgumentException("That doesn't look like a web address."))
        if (uri.scheme == "http" && !BuildConfig.ALLOW_HTTP) {
            return Result.failure(IllegalArgumentException("For your security the app only connects over https://."))
        }
        val port = if (uri.port != -1) ":${uri.port}" else ""
        return Result.success("${uri.scheme}://${uri.host}$port")
    }

    /** Checks that the address really is a Student Platform server (its health endpoint answers). */
    fun verify(origin: String): Result<Unit> = runCatching {
        val conn = URL("$origin/api/health").openConnection() as HttpURLConnection
        conn.connectTimeout = 10_000
        conn.readTimeout = 10_000
        conn.setRequestProperty("Accept", "application/json")
        try {
            val code = conn.responseCode
            val body = (if (code < 400) conn.inputStream else conn.errorStream)?.bufferedReader()?.readText().orEmpty()
            val json = runCatching { JSONObject(body) }.getOrNull()
            if (json == null || !json.has("version")) error("This address isn't a Student Platform server.")
            if (code != 200) error("The platform is having a problem right now. Try again in a few minutes.")
        } finally {
            conn.disconnect()
        }
    }

    fun userAgentSuffix() = " StudentPlatformApp/android/${BuildConfig.VERSION_NAME.substringBefore('-')}"
}
