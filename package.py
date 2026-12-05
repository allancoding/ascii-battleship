#!/usr/bin/env python3
import ctypes
import json
import os
import platform
import shutil
import stat
import subprocess
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"


def require_tool(name):
    tool = shutil.which(name)
    if tool is None:
        raise SystemExit(f"Required tool '{name}' was not found on PATH.")
    return tool


def run(args, cwd=None):
    result = subprocess.run([str(arg) for arg in args], cwd=cwd)
    if result.returncode:
        raise SystemExit(f"Command failed with exit code {result.returncode}: {args[0]}")


def remove(path):
    if path.is_dir():
        def make_writable_and_retry(function, target, error):
            target = Path(target)
            target.chmod(target.stat().st_mode | stat.S_IWRITE)
            function(target)

        shutil.rmtree(path, onerror=make_writable_and_retry)
    elif path.exists():
        path.unlink()


def remove_file(path):
    if path.exists():
        path.chmod(path.stat().st_mode | stat.S_IWRITE)
        path.unlink()


def require_csharp_compiler():
    windows = Path(os.environ.get("WINDIR", r"C:\Windows"))
    candidates = [
        windows / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe",
        windows / "Microsoft.NET" / "Framework" / "v4.0.30319" / "csc.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit("The .NET Framework C# compiler (csc.exe) is required for the Windows portable build.")


def notify_file_changed(path):
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    notify_change = shell32.SHChangeNotify
    notify_change.argtypes = (
        ctypes.c_long, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_void_p,
    )
    notify_change.restype = None
    full_path = str(Path(path).resolve())
    notify_change(0x2000, 0x1005, full_path, None)
    notify_change(0x1000, 0x1005, str(Path(full_path).parent), None)


def build_windows_portable(
    image_dir, stage_dir, target, name, display_name, version, description, vendor, copyright, icon, compiler
):
    archive_path = stage_dir / "portable.zip"
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(image_dir.rglob("*")):
            if path.is_file():
                archive.write(path, Path(name) / path.relative_to(image_dir))

    config_path = stage_dir / "portable-config.txt"
    config_path.write_text(f"{name}\n{version}\n", encoding="ascii")

    version_parts = version.split(".")
    if not 2 <= len(version_parts) <= 4 or any(not part.isdigit() for part in version_parts):
        raise SystemExit(f"Invalid .NET launcher version: {version}")
    assembly_version = ".".join(version_parts + ["0"] * (4 - len(version_parts)))
    assembly_info = stage_dir / "AssemblyInfo.cs"
    assembly_info.write_text(
        "using System.Reflection;\n"
        f"[assembly: AssemblyTitle({json.dumps(description)})]\n"
        f"[assembly: AssemblyCompany({json.dumps(vendor)})]\n"
        f"[assembly: AssemblyProduct({json.dumps(display_name)})]\n"
        f"[assembly: AssemblyCopyright({json.dumps(copyright)})]\n"
        f"[assembly: AssemblyVersion({json.dumps(assembly_version)})]\n"
        f"[assembly: AssemblyFileVersion({json.dumps(assembly_version)})]\n"
        f"[assembly: AssemblyInformationalVersion({json.dumps(version)})]\n",
        encoding="ascii",
    )

    remove_file(target)
    run(
        [
            compiler,
            "/nologo",
            "/target:winexe",
            "/platform:x64",
            f"/out:{target}",
            f"/win32icon:{icon}",
            f"/resource:{archive_path},portable.zip",
            f"/resource:{config_path},portable-config.txt",
            "/reference:System.IO.Compression.dll",
            ROOT / "portable_launcher.cs",
            assembly_info,
        ]
    )
    if not target.is_file():
        raise SystemExit(f"The C# compiler did not create the portable executable: {target}")
    notify_file_changed(target)
    return target


def main():
    config = json.loads((Path(__file__).with_name("package.json")).read_text(encoding="utf-8"))
    system = platform.system()
    platforms = {
        "Windows": ("windows", ".ico"),
        "Linux": ("linux", ".svg"),
        "Darwin": ("macos", ".icns"),
    }
    if system not in platforms:
        raise SystemExit("Build this package on Windows, Linux, or macOS.")
    platform_name, icon_extension = platforms[system]

    tools = {name: require_tool(name) for name in ("javac", "jar", "jpackage")}
    appimagetool = require_tool(os.environ.get("APPIMAGETOOL", "appimagetool")) if system == "Linux" else None
    version = os.environ.get("APP_VERSION", config["version"])
    classes = BUILD / "classes"
    inputs = BUILD / "input"
    native = BUILD / "native"
    appdir = BUILD / "AppDir"
    installer_stage = BUILD / "windows-installer-output"
    portable_image_root = BUILD / "portable-app-image"
    portable_stage = BUILD / "portable-sfx"
    output_dir = ROOT / "dist" / platform_name
    icon = ROOT / f"{config['icon']}{icon_extension}"
    if not icon.is_file():
        raise SystemExit(f"Missing {system} application icon: {icon}")

    sources = sorted((ROOT / "src").rglob("*.java"))
    if not sources:
        raise SystemExit(f"No Java source files found under {ROOT / 'src'}.")
    for path in (classes, inputs, native, appdir, installer_stage, portable_image_root, portable_stage):
        remove(path)
    classes.mkdir(parents=True)
    inputs.mkdir(parents=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    run([tools["javac"], "-encoding", "UTF-8", "-cp", ROOT / "lib" / "*",
         "-d", classes, *sources])
    run([tools["jar"], "xf", ROOT / "lib" / "jansi.jar"], cwd=classes)
    app_jar = inputs / config["mainJar"]
    run([tools["jar"], "--create", "--file", app_jar, "--manifest",
         ROOT / "manifest.txt", "-C", classes, "."])

    common = [
        tools["jpackage"],
        "--name", config["name"],
        "--app-version", version,
        "--description", config["description"],
        "--vendor", config["vendor"],
        "--copyright", config["copyright"],
        "--input", inputs,
        "--main-jar", config["mainJar"],
        "--main-class", config["mainClass"],
        "--java-options", "--enable-native-access=ALL-UNNAMED",
    ]

    if system == "Windows":
        installer_stage.mkdir(parents=True)
        run([*common, "--type", "exe", "--icon", icon,
             "--win-console", "--win-menu", "--win-shortcut",
             "--dest", installer_stage])
        installer = installer_stage / f"{config['name']}-{version}.exe"
        if not installer.is_file():
            raise SystemExit(f"jpackage did not create the Windows installer: {installer}")
        remove_file(output_dir / installer.name)
        shutil.move(installer, output_dir / installer.name)
        print(f"Windows installer created in {output_dir}")

        compiler = require_csharp_compiler()
        run([*common, "--type", "app-image", "--icon", icon,
             "--win-console", "--dest", portable_image_root])
        image_dir = portable_image_root / config["name"]
        if not image_dir.is_dir():
            raise SystemExit(f"jpackage did not create the portable app image: {image_dir}")
        portable_exe = output_dir / f"{config['name']}-{version}-portable.exe"
        portable_stage.mkdir(parents=True)
        portable_exe = build_windows_portable(
            image_dir,
            portable_stage,
            portable_exe,
            config["name"],
            config["displayName"],
            version,
            config["description"],
            config["vendor"],
            config["copyright"],
            icon,
            compiler,
        )
        print(f"Portable Windows executable created at {portable_exe}")
        return

    if system == "Darwin":
        run([*common, "--type", "dmg", "--icon", icon, "--dest", output_dir])
        print(f"macOS disk image created in {output_dir}")
        return

    run([*common, "--type", "app-image", "--dest", native])
    shutil.copytree(native / config["name"], appdir)
    shutil.copy2(icon, appdir / f"{config['name']}.svg")
    (appdir / f"{config['name']}.desktop").write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={config['displayName']}\n"
        f"Comment={config['description']}\n"
        "Exec=AppRun\n"
        f"Icon={config['name']}\n"
        f"Categories={config['linuxCategory']};\n"
        "Terminal=true\n",
        encoding="utf-8",
    )
    app_run = appdir / "AppRun"
    app_run.write_text(
        '#!/bin/sh\nHERE="$(dirname "$(readlink -f "$0")")"\n'
        f'exec "$HERE/bin/{config["name"]}" "$@"\n',
        encoding="utf-8",
    )
    app_run.chmod(0o755)

    artifact = output_dir / f"{config['name']}-{platform.machine()}.AppImage"
    remove(artifact)
    run([Path(appimagetool), appdir, artifact])
    artifact.chmod(0o755)
    print(f"Linux AppImage created at {artifact}")


if __name__ == "__main__":
    main()
