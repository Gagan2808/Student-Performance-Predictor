# Student Platform apps: Android, Windows and browser install

Students can use the Student Platform in three ways. All of them connect to the **same backend and
database**, so one account, one profile and the same saved predictions work everywhere.

```
 Website (any browser) ─┐
 Installed web app (PWA)┤
 Android app (APK)      ├──►  Student Platform backend (FastAPI)  ──►  one database
 Windows app (.exe)     ┘      login, sessions, roles, rate limits,      (PostgreSQL in production)
                                notifications, update feeds
```

The Android and Windows apps are secure app windows around the school's own platform. Every feature and fix
on the website is in the apps immediately, with no new app release needed. A new app release is only needed
when the app shell itself changes.

| | Website | Install from browser (PWA) | Android app | Windows app |
|---|---|---|---|---|
| Install | none | browser menu or **Install app** button | APK from the download page | `.exe` from the download page |
| Same account and data | ✅ | ✅ | ✅ | ✅ |
| Home-screen or desktop icon | – | ✅ | ✅ | ✅ (desktop and Start menu) |
| Notifications | while open, with permission | while open, with permission | ✅ in the background (about every 15 min) | while open, with permission |
| Updates | always current | "Update now" bar | asks at start-up, then downloads | asks, downloads, verifies SHA-512, asks to restart |
| Offline | offline page | offline page | offline screen + retry | offline page + retry |
| Uninstall | – | app menu → Uninstall | press and hold the icon → Uninstall | Settings → Apps → Uninstall |

**macOS:** a Mac app is not built (it needs a Mac and an Apple Developer account for signing and notarisation).
Mac users install the platform from their browser (Chrome, Edge, or Safari 17+ → *File → Add to Dock*). The
admin panel accepts a Mac build (`.dmg` or zipped `.app`) if you make one later, and the download page then offers it.

---

## For students

Open the platform and click **Download app** (top bar, or "Prefer an app?" on the login page). The page
detects your device and recommends the best option:

* **Android phone or tablet:** tap *Download for Android*, open the file, allow "Install unknown apps" for your
  browser if asked, tap *Install*. Open **Student Platform** and log in.
* **iPhone or iPad:** in Safari tap **Share → Add to Home Screen**. (Apple only allows App Store apps, so this
  is the supported way to get an app icon.)
* **Windows PC:** download and run `StudentPlatform-Setup-1.0.0.exe`. It installs for you only (no administrator
  rights needed) and adds a desktop and Start-menu shortcut. If SmartScreen says "Windows protected your PC",
  click **More info → Run anyway** (see *Code signing* below for why).
* **Chromebook, Mac, Linux:** use **Install app** in Chrome or Edge, or just use the website.

The first time an app opens, it asks for your school's platform address (unless the school built it in).
After that, log in as usual.

---

## For administrators: publishing a release

**Admin → Apps** (`#/admin/apps`):

1. **Add a release:** choose the platform, enter the version (e.g. `1.1.0`, always higher than the last), write
   *What's new*, then either **upload the file** or **link to a file** hosted elsewhere (must be `https://`, for
   example a GitHub Release asset).
   * Uploads are checked by content: an APK must be a signed Android package and a Windows file must be a real
     `.exe` installer. Renamed or fake files are rejected. SHA-256 (shown to students) and SHA-512 (used by the
     Windows updater) are calculated automatically.
2. The release is saved as a **draft** and invisible to students. Press **Publish** and choose whether to
   **Notify all students** (they get an in-app notification; Android users also get a phone notification).
3. Installed apps see the new version: Android asks at the next start, Windows asks within a few hours
   (or via *Help → Check for updates*).
4. **Withdraw** removes a release from the download page and update checks (installed apps keep working).
   Only withdrawn or draft releases can be **deleted**; deleting also removes its "new version" notification.
5. **Availability** switches hide a platform's download entirely (and its update checks). **Support email**
   appears on the download page.
6. **Downloads, last 30 days** and per-platform totals are shown at the top and bottom.

Releases can only be managed by administrators (students get 403 on every app-management API).

**Where uploaded files live:** `RELEASES_DIR` (default `instance/releases`). On cloud hosts whose disk is wiped
on each deploy (for example Render's free plan), either attach a persistent disk and point `RELEASES_DIR` at it,
or publish releases as **links** to GitHub Releases. Automatic Windows updates need the installer's SHA-512,
which the platform computes for **uploaded** files; linked Windows releases are still offered on the download
page and announced, but the in-app updater only installs uploaded ones.

---

## Android app: two ways to use it

On first start the app offers:

* **Start on this phone** (no account, no internet, no server). The full student experience runs inside the app:
  predictions, what-if analysis, history and progress chart, *How it works* with *Explore the data*, and the profile.
  The website is packaged in the APK, predictions come from the platform's trained model running natively in
  Kotlin (`LocalModel`, exported by `tools/export_model.py`; a unit test proves it gives the same answers as the server),
  and data is kept in a private SQLite database on the phone (excluded from backups; *Delete all my data* in the
  profile wipes it).
* **Connect to your school**: enter the school's platform address to use the school account, notifications,
  app updates and teacher/admin features, all on the shared backend.

The student can switch later (*My profile → Connect to a school server*). On-phone data stays on the phone.

**Download link for students:** publish the signed APK once as a GitHub Release (GitHub → *Releases* →
*Draft a new release* → tag e.g. `android-v2.0.0` → attach the file **named `StudentPlatform.apk`** → *Publish*).
From then on this permanent link always downloads the newest APK:
`https://github.com/Gagan2808/Student-Performance-Predictor/releases/latest/download/StudentPlatform.apk`
(it only works once a release with that file exists). Admin → Apps on a running platform is the other option.

## Building the Android app (`apps/android`)

Kotlin, single-activity app (`minSdk 26` = Android 8.0, `targetSdk 35`), about 0.8 MB.

```bash
cd apps/android
./gradlew assembleDebug                      # app/build/outputs/apk/debug/app-debug.apk (testing; allows http)
```

**Release build (what students install).** Create your signing key once and keep it safe and backed up.
**Every future update must be signed with the same key**, or Android refuses to install it.

```bash
keytool -genkeypair -v -keystore student-platform.jks -alias studentplatform \
        -keyalg RSA -keysize 3072 -validity 10000          # asks for passwords; store them in a password manager
export SPP_KEYSTORE=/path/to/student-platform.jks SPP_KEY_ALIAS=studentplatform
export SPP_KEYSTORE_PASSWORD=...  SPP_KEY_PASSWORD=...
export STUDENT_PLATFORM_URL=https://students.yourschool.org   # optional: skip the address screen
./gradlew assembleRelease     # app/build/outputs/apk/release/app-release.apk  → upload in Admin → Apps
./gradlew bundleRelease       # app/build/outputs/bundle/release/app-release.aab → for Google Play
```

For each new version, raise `appVersionName` **and** `appVersionCode` in `gradle.properties`.

**Making an update of the APK (step by step):**
1. If the model was retrained (`python train.py`), export it into the app:
   `python apps/android/tools/export_model.py` (writes `app/src/main/assets/model/*.json` and the test fixtures).
2. Raise `appVersionName` (e.g. `2.1.0`) and `appVersionCode` (e.g. `4`) in `apps/android/gradle.properties`.
3. Set the four `SPP_*` variables for **your** release key (the same key every time), then run
   `./gradlew testReleaseUnitTest assembleRelease`. The unit tests must pass: they check that the phone's answers
   match Python's.
4. Publish `app/build/outputs/apk/release/app-release.apk`: as a new GitHub Release with the file named
   `StudentPlatform.apk` (the "latest" link above then points to it), and/or in Admin → Apps.
5. Phones that have the app install it over the old version and keep their data. Android refuses it if the
   signing key differs.
Release builds connect over **https only** and refuse plain `http://`.

What the app does: first-start server setup (it checks that the address is a Student Platform), a secure WebView
locked to that server (other links open in the browser), login cookies kept in the app's private storage,
file uploads (CSV) and downloads to *Downloads*, background notifications via WorkManager (no third-party
push service), an update check at start-up, back-button navigation, an offline screen with retry, a splash screen,
an adaptive icon, and no app-data backup (the session never leaves the phone).

**Google Play** (optional, needs your accounts):
1. A Google Play Console developer account (one-time registration fee).
2. Upload `app-release.aab`. Turn on **Play App Signing** (Google keeps the final signing key; your key becomes the upload key).
3. Provide a **privacy policy URL**, the data-safety form (account email and name, predictions; no ads or tracking),
   content rating, and screenshots (`src/student_platform/static/img/` has real ones).
4. Play apps update through Play. Keep publishing the APK in Admin → Apps for students outside Play.

**Push notifications through Firebase (FCM)** would allow instant delivery even with the app closed for days.
That needs a Firebase project (`google-services.json`) and server credentials from your Google account, so it
isn't included. The built-in background check works without any third-party account.

---

## Building the Windows app (`apps/desktop`)

Electron 33 + `electron-updater`, packaged as a one-click NSIS installer (about 80 MB).

```bash
cd apps/desktop
npm ci
# optional: put your platform address in app-config.json → {"defaultServerUrl": "https://students.yourschool.org"}
npm run dist:win              # dist/StudentPlatform-Setup-<version>.exe  → upload in Admin → Apps
npm start                     # run from source for development
```

Raise `"version"` in `package.json` for each release. The build works on Windows, Linux or macOS
(`build/build-win.js` explains how it avoids needing Wine; `build/after-pack.js` sets the icon and version details).

What the app does: a single-instance window with the platform, a first-start server setup with address check,
https only (plain http only for the school's own network, e.g. `192.168.x.x`), navigation locked to the
platform, only the *notifications* permission allowed, a sandboxed renderer with no Node.js access for web pages,
an offline page with retry, a menu (change server, reload, zoom, check for updates, about), Windows notifications,
desktop and Start-menu shortcuts, and an uninstaller (Settings → Apps). Settings and login stay in
`%APPDATA%\Student Platform`.

**Updates:** the app reads `https://<platform>/api/apps/update/windows/latest.yml` at start-up and every 6 hours.
It **asks** before downloading, verifies the file's SHA-512 against the platform's record, then asks again
before restarting to install. Nothing installs silently.

**Code signing** (recommended for real use): unsigned installers trigger SmartScreen warnings until they become
"known". Buy a code-signing certificate (EV or OV; organisations can also use Azure Trusted Signing), then set
`CSC_LINK` / `CSC_KEY_PASSWORD` (or a `signtool` hook) before `npm run dist:win`. electron-builder signs both the
installer and the app, and with a signed app `electron-updater` also checks the publisher of each update.

---

## Installable web app (PWA)

* `manifest.webmanifest`: name, icons (including maskable), standalone mode, theme and splash colours,
  shortcuts, screenshots.
* `sw.js` (service worker): caches only **public static files** (styles, scripts, icons, the offline page).
  **API responses are never cached**, so no student data is stored on the device for offline use.
* Website files are served from versioned addresses (`/v/<fingerprint>/static/...`), so every deploy is
  picked up and an old cached script can never get stuck on a device.
* When a new version is deployed, open pages show **"A new version is ready – Update now"**; it switches only
  when the student presses it.
* There's a connection indicator ("You're offline" / "Back online") and an offline page that reloads by itself
  when the server answers again.
* **Requires HTTPS in production** (browsers only allow installs and service workers on secure sites;
  `localhost` is the exception for testing).
