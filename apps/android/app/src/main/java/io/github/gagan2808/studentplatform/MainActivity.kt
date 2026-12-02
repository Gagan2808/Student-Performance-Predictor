package io.github.gagan2808.studentplatform

import android.Manifest
import android.annotation.SuppressLint
import android.app.DownloadManager
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.view.View
import android.webkit.CookieManager
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.ProgressBar
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.splashscreen.SplashScreen.Companion.installSplashScreen

/**
 * The Student Platform app: the school's own website in a secure, app-like window.
 * Logins, profiles and data live on the one shared backend, exactly as on the website.
 */
class MainActivity : AppCompatActivity() {
    private lateinit var web: WebView
    private lateinit var errorView: View
    private lateinit var loading: ProgressBar
    private lateinit var origin: String
    private var fileCallback: ValueCallback<Array<Uri>>? = null

    @Volatile var currentPageIsTrusted = false
        private set
    var phoneMode = false
        private set
    val localApi by lazy { LocalApi(applicationContext) }
    private val assetLoader by lazy { WebAssets.loader(this) }
    var notificationPermissionDenied = false
        private set

    private val pickFile = registerForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
        fileCallback?.onReceiveValue(uris.toTypedArray())
        fileCallback = null
    }
    private val askNotifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        notificationPermissionDenied = !granted
        if (granted) NotificationWorker.schedule(this)
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        installSplashScreen()
        super.onCreate(savedInstanceState)
        when (ServerConfig.mode(this)) {
            ServerConfig.MODE_PHONE -> { phoneMode = true; origin = WebAssets.ORIGIN }
            ServerConfig.MODE_SERVER -> origin = ServerConfig.get(this) ?: run { openSetup(); return }
            else -> { openSetup(); return }
        }
        setContentView(R.layout.activity_main)
        web = findViewById(R.id.web)
        errorView = findViewById(R.id.error_view)
        loading = findViewById(R.id.loading)
        findViewById<Button>(R.id.retry).setOnClickListener { errorView.visibility = View.GONE; web.reload() }
        findViewById<Button>(R.id.change_server).setOnClickListener { openSetup() }

        CookieManager.getInstance().apply { setAcceptCookie(true); setAcceptThirdPartyCookies(web, false) }
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            setSupportMultipleWindows(false)
            mediaPlaybackRequiresUserGesture = true
            userAgentString += ServerConfig.userAgentSuffix()
        }
        web.addJavascriptInterface(NativeBridge(this), "StudentPlatformNative")
        web.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
                if (phoneMode) assetLoader.shouldInterceptRequest(request.url) else null

            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val url = request.url.toString()
                if (isTrusted(url)) return false
                // Anything outside the platform (links in announcements, GitHub, etc.) opens in the browser.
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, request.url)) }
                return true
            }
            override fun onPageStarted(view: WebView, url: String, favicon: android.graphics.Bitmap?) {
                currentPageIsTrusted = isTrusted(url)
                loading.visibility = View.VISIBLE
            }
            override fun onPageFinished(view: WebView, url: String) {
                currentPageIsTrusted = isTrusted(url)
                loading.visibility = View.GONE
                CookieManager.getInstance().flush()  // keep the login across restarts
            }
            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) { errorView.visibility = View.VISIBLE; loading.visibility = View.GONE }
            }
        }
        web.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                fileCallback?.onReceiveValue(null)
                fileCallback = callback
                val type = params.acceptTypes.firstOrNull { it.contains('/') } ?: "*/*"
                runCatching { pickFile.launch(type) }.onFailure { fileCallback = null; callback.onReceiveValue(null) }
                return true
            }
        }
        web.setDownloadListener { url, userAgent, disposition, mimeType, _ ->
            if (!url.startsWith("http")) return@setDownloadListener  // blob: files are saved through NativeBridge.saveFile
            val name = URLUtil.guessFileName(url, disposition, mimeType)
            val req = DownloadManager.Request(Uri.parse(url))
                .addRequestHeader("Cookie", CookieManager.getInstance().getCookie(url) ?: "")
                .addRequestHeader("User-Agent", userAgent)
                .setMimeType(mimeType)
                .setTitle(name)
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name)
            getSystemService(DownloadManager::class.java).enqueue(req)
            Toast.makeText(this, getString(R.string.downloading, name), Toast.LENGTH_SHORT).show()
        }
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (web.canGoBack()) web.goBack() else { isEnabled = false; onBackPressedDispatcher.onBackPressed() }
            }
        })

        Notifications.ensureChannel(this)
        val start = if (phoneMode) "$origin/index.html" else "$origin/"
        if (savedInstanceState != null) web.restoreState(savedInstanceState)
        else web.loadUrl(start + (intent.getStringExtra(EXTRA_OPEN) ?: ""))
        if (!phoneMode) {  // school-server features: background notifications and app updates from the server
            if (Notifications.permitted(this)) NotificationWorker.schedule(this)
            UpdateChecker.check(this, origin)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        intent.getStringExtra(EXTRA_OPEN)?.let { if (::web.isInitialized) web.loadUrl((if (phoneMode) "$origin/index.html" else "$origin/") + it) }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        if (::web.isInitialized) web.saveState(outState)
    }

    override fun onPause() {
        super.onPause()
        CookieManager.getInstance().flush()
    }

    private fun isTrusted(url: String): Boolean = url == origin || url.startsWith("$origin/")

    fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT >= 33) askNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
        else NotificationWorker.schedule(this)
    }

    fun openSetup() {
        ServerConfig.clear(this)  // lets the student choose again (on-phone data stays on the phone)
        startActivity(Intent(this, SetupActivity::class.java))
        finish()
    }

    companion object {
        const val EXTRA_OPEN = "open"
    }
}
