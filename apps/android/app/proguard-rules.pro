# Keep the JavaScript bridge methods the web app calls.
-keepclassmembers class io.github.gagan2808.studentplatform.NativeBridge {
    @android.webkit.JavascriptInterface <methods>;
}
