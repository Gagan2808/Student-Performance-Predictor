plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val appVersionName: String = providers.gradleProperty("appVersionName").get()
val appVersionCode: Int = providers.gradleProperty("appVersionCode").get().toInt()
val defaultServer: String = (System.getenv("STUDENT_PLATFORM_URL")
    ?: providers.gradleProperty("studentPlatformUrl").orNull ?: "").trim().trimEnd('/')

// The website (src/student_platform/static) is packaged into the app for on-phone mode.
// It is copied at build time, so the repository keeps a single copy of the frontend.
val webSource = rootProject.projectDir.resolve("../../src/student_platform/static")
val webAssets = layout.buildDirectory.dir("generated/webassets")
val copyWebAssets by tasks.registering(Sync::class) {
    // index.html at the root, everything else under /static/ - the same addresses the server uses.
    from(webSource) { include("index.html") }
    from(webSource) { into("static"); exclude("sw.js", "index.html") }   // no service worker in the app: files are local
    into(webAssets.map { it.dir("web") })
}

android {
    namespace = "io.github.gagan2808.studentplatform"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.github.gagan2808.studentplatform"
        minSdk = 26          // Android 8.0
        targetSdk = 35       // required by Google Play for new apps
        versionCode = appVersionCode
        versionName = appVersionName
        buildConfigField("String", "DEFAULT_SERVER_URL", "\"$defaultServer\"")
    }

    // Release signing comes from environment variables, never from files in the repository.
    // Create a key once with keytool (see apps/android/README.md) and keep it safe: every update
    // must be signed with the same key or Android refuses to install it.
    val keystorePath = System.getenv("SPP_KEYSTORE")
    signingConfigs {
        if (keystorePath != null) {
            create("release") {
                storeFile = file(keystorePath)
                storePassword = System.getenv("SPP_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("SPP_KEY_ALIAS")
                keyPassword = System.getenv("SPP_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        debug {
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-debug"
            buildConfigField("boolean", "ALLOW_HTTP", "true")   // local testing over the Wi-Fi network
        }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            buildConfigField("boolean", "ALLOW_HTTP", "false")  // production: HTTPS only
            if (keystorePath != null) signingConfig = signingConfigs.getByName("release")
        }
    }
    buildFeatures { buildConfig = true }
    sourceSets["main"].assets.srcDir(webAssets)
    testOptions { unitTests.isReturnDefaultValues = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-ktx:1.9.3")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("androidx.work:work-runtime-ktx:2.9.1")
    implementation("androidx.core:core-splashscreen:1.0.1")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")   // real org.json for JVM unit tests (Android's is a stub there)
}

tasks.named("preBuild") { dependsOn(copyWebAssets) }
