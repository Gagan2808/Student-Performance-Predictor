// Sets the Windows .exe icon and version details without needing Wine or Windows tools (pure JavaScript).
const fs = require("node:fs");
const path = require("node:path");
const ResEdit = require("resedit");

exports.default = async function afterPack(context) {
  if (context.electronPlatformName !== "win32") return;
  const name = context.packager.appInfo.productFilename;
  const exePath = path.join(context.appOutDir, `${name}.exe`);
  const version = context.packager.appInfo.version;
  const exe = ResEdit.NtExecutable.from(fs.readFileSync(exePath), { ignoreCert: true });
  const res = ResEdit.NtExecutableResource.from(exe);
  const iconFile = ResEdit.Data.IconFile.from(fs.readFileSync(path.join(__dirname, "icon.ico")));
  ResEdit.Resource.IconGroupEntry.replaceIconsForResource(res.entries, 1, 1033, iconFile.icons.map((i) => i.data));
  const vi = ResEdit.Resource.VersionInfo.fromEntries(res.entries)[0];
  const [a, b, c] = version.split(".").map(Number);
  vi.setFileVersion(a, b, c, 0, 1033);
  vi.setProductVersion(a, b, c, 0, 1033);
  vi.setStringValues({ lang: 1033, codepage: 1200 }, {
    FileDescription: "Student Platform", ProductName: "Student Platform", CompanyName: "Student Platform",
    LegalCopyright: "Student Platform", OriginalFilename: `${name}.exe`, InternalName: name,
    FileVersion: version, ProductVersion: version,
  });
  vi.outputToResourceEntries(res.entries);
  res.outputResource(exe);
  fs.writeFileSync(exePath, Buffer.from(exe.generate()));
  console.log(`  • set icon and version ${version} on ${path.basename(exePath)}`);
};
