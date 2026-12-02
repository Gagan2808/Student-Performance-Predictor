// Builds the Windows installer (StudentPlatform-Setup-<version>.exe) on Windows, Linux or macOS.
//
// electron-builder makes the NSIS uninstaller by RUNNING the half-built installer, which needs Wine on
// Linux/macOS. It also contains a pure-JavaScript extractor (UninstallerReader) that it uses on newer Macs
// where Wine can't run. Off Windows we switch that path on, so no Wine is needed. Nothing else uses this check.
"use strict";
const macosVersion = require("app-builder-lib/out/util/macosVersion");
if (process.platform !== "win32") macosVersion.isMacOsCatalina = () => true;

const builder = require("electron-builder");
builder
  .build({ targets: builder.Platform.WINDOWS.createTarget("nsis", builder.Arch.x64) })
  .then((files) => console.log("Built:\n  " + files.join("\n  ")))
  .catch((err) => { console.error(err); process.exit(1); });
