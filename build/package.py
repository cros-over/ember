import argparse
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


REPO = Path(__file__).resolve().parent.parent
ROOT = Path(os.environ.get("EMBER_BUILD_ROOT", Path.home() / "ember-build")).resolve()
SUMMARY = "ChromeOS Ash desktop environment for Linux"
URL = "https://github.com/cros-over"
CHROMIUM = re.compile(
    r"chrome|chrome_crashpad_handler|icudtl\.dat|snapshot_blob\.bin|vk_swiftshader_icd\.json"
    r"|[^/]+\.pak|lib[^/]+\.so(\.\d+)*|locales/[^/]+\.pak|(MEIPreload|IwaKeyDistribution)/.+")

DEBIAN = {
    "Depends": "python3 python3-gi gir1.2-gtk-3.0 gir1.2-vte-2.91 dbus-daemon x11-utils "
               "x11-xserver-utils xinput xkb-data xbindkeys xdotool fontconfig procps bindfs fuse3 "
               "xdg-user-dirs i3lock",
    "Recommends": "xserver-xorg lightdm gir1.2-lightdm-1 network-manager pulseaudio-utils "
                  "bluez brightnessctl xss-lock mate-polkit pkexec qt6-wayland",
}
FEDORA = {
    "Requires": "python3 python3-gobject gtk3 vte291 /usr/bin/dbus-run-session /usr/bin/xdpyinfo "
                "/usr/bin/xwininfo /usr/bin/xset /usr/bin/xrandr /usr/bin/xinput "
                "/usr/bin/setxkbmap xkeyboard-config xbindkeys xdotool fontconfig procps-ng bindfs "
                "fuse3 xdg-user-dirs i3lock",
    "Recommends": "xorg-x11-server-Xorg lightdm lightdm-gobject NetworkManager NetworkManager-tui "
                  "pulseaudio-utils bluez brightnessctl xss-lock",
}
ARCH = {
    "depend": "python python-gobject gtk3 vte3 dbus xorg-xdpyinfo xorg-xwininfo xorg-xset "
              "xorg-xrandr xorg-xinput xorg-setxkbmap xkeyboard-config "
              "xbindkeys xdotool fontconfig procps-ng xdg-user-dirs i3lock nss nspr alsa-lib "
              "expat libcap libx11 libxcomposite libxdamage libxext libxfixes libxkbcommon "
              "libxrandr libxtst systemd-libs gcc-libs",
    "optdepend": "bindfs:_Home_and_Root_in_Files xorg-server lightdm networkmanager libpulse "
                 "bluez bluez-utils brightnessctl xss-lock",
}


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, **kwargs)


def output(*args, **kwargs):
    return run(*args, stdout=subprocess.PIPE, **kwargs).stdout


def install(source, target, mode=0o644):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    target.chmod(mode)


def chromium(out, target):
    checkout = out.parent.parent
    deps = output(str(checkout / "buildtools/linux64/gn"), "desc", str(out),
                  "//chrome:chrome", "runtime_deps", cwd=checkout)
    names = {os.path.normpath(line) for line in deps.splitlines()}
    names = {name for name in names if CHROMIUM.fullmatch(name)}
    names |= {str(p.relative_to(out)) for p in (out / "resources").rglob("*") if p.is_file()}

    def copy(name):
        source, dest = out / name, target / name
        with source.open("rb") as file:
            elf = file.read(4) == b"\x7fELF"
        install(source, dest, 0o755 if elf else 0o644)
        if elf:
            run("strip", "--strip-unneeded", str(dest))

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        list(pool.map(copy, sorted(names)))
    install(out / "chrome_sandbox", target / "chrome-sandbox", 0o4755)


def stage(out, target):
    lib = target / "usr/lib/ember"
    chromium(out, lib / "chromium")
    source = REPO / "src"
    for name in ("ember_account", "ember_apps", "ember_connections", "ember_controls", "ember_devices",
                 "ember_files", "ember_greeter", "ember_linux"):
        install(source / f"{name}.py", lib / f"{name}.py")
    install(source / "avatars.txt", lib / "avatars.txt")
    for path in (source / "assets").rglob("*"):
        if path.is_file():
            install(path, lib / "assets" / path.relative_to(source / "assets"))
    for path in (ROOT / "terminal").rglob("*"):
        if path.is_file():
            install(path, lib / "terminal" / path.relative_to(ROOT / "terminal"))
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    run(sys.executable, "-I", str(source / "ember_account.py"), str(cache / "ember/avatars"),
        str(lib / "avatars"))
    for name in ("ember-session", "ember-greeter", "ember-terminal", "ember-login-shell"):
        install(source / name, target / "usr/bin" / name, 0o755)
    for name in ("xsessions/ember.desktop", "xgreeters/ember-greeter.desktop"):
        desktop = target / "usr/share" / name
        desktop.parent.mkdir(parents=True)
        desktop.write_text((source / desktop.name).read_text().replace("/usr/local/bin", "/usr/bin"))
    for name in ("LICENSE.txt", "src/LICENSE.chromium", "src/terminal/LICENSE"):
        rename = "LICENSE.libapps" if "terminal" in name else Path(name).name
        install(REPO / name, target / "usr/share/doc/ember" / rename)
    for path in (target, *target.rglob("*")):
        if path.is_dir():
            path.chmod(0o755)


def libraries(target):
    """Maps each system library Chromium links to onto its resolved path."""
    chrome = target / "usr/lib/ember/chromium/chrome"
    found = {}
    for line in output("ldd", str(chrome)).splitlines():
        if "not found" in line:
            raise SystemExit(f"Unresolved library: {line.strip()}")
        name, arrow, path = line.strip().partition(" => ")
        if arrow and not path.startswith(str(target)):
            found[name] = os.path.realpath(path.rsplit(" (", 1)[0])
    return found


def deb(target, dist, version, level, libs):
    owners = output("dpkg-query", "-S", *sorted(set(libs.values())))
    linked = {line.split(":", 1)[0] for line in owners.splitlines()}
    linked = {f"{n} | {n.removesuffix('t64')}" if n.endswith("t64") else n for n in linked}
    size = sum(p.stat().st_size for p in (target / "usr").rglob("*") if p.is_file()) // 1024
    control = target / "DEBIAN/control"
    control.parent.mkdir()
    control.write_text(
        f"Package: ember\nVersion: {version}\nArchitecture: amd64\nSection: x11\n"
        f"Priority: optional\nMaintainer: Ember <ember@localhost>\nHomepage: {URL}\n"
        f"Installed-Size: {size}\n"
        f"Depends: {', '.join(sorted(linked | set(DEBIAN['Depends'].split())))}\n"
        f"Recommends: {', '.join(DEBIAN['Recommends'].split())}\n"
        f"Description: {SUMMARY}\n")
    control.parent.chmod(0o755)
    path = dist / f"ember_{version}_amd64.deb"
    try:
        run("dpkg-deb", "--root-owner-group", "-Zzstd", f"-z{level}", "--build", str(target), str(path))
    finally:
        shutil.rmtree(control.parent)
    return path


def rpm(target, dist, version, level, libs):
    work = target.parent / "rpm"
    requires = FEDORA["Requires"].split() + [f"{n}()(64bit)" for n in sorted(libs)]
    spec = target.parent / "ember.spec"
    lines = [
        "Name: ember", f"Version: {version}", "Release: 1", f"Summary: {SUMMARY}",
        "License: BSD-2-Clause AND BSD-3-Clause", f"URL: {URL}", "AutoReqProv: no",
        *(f"Requires: {name}" for name in requires),
        *(f"Recommends: {name}" for name in FEDORA["Recommends"].split()),
        "%global __os_install_post %{nil}", "%global debug_package %{nil}",
        "%global _build_id_links none",
        "%description", f"{SUMMARY}.", "%install", "mkdir -p %{buildroot}",
        f"cp -al {target}/usr %{{buildroot}}/", "%files", "%defattr(-,root,root,-)",
        "/usr/bin/ember-*", "/usr/lib/ember", "/usr/share/xsessions/ember.desktop",
        "/usr/share/xgreeters/ember-greeter.desktop",
        "/usr/share/doc/ember",
    ]
    spec.write_text("\n".join(lines) + "\n")
    run("rpmbuild", "-bb", "--quiet", "--target", "x86_64", "--define", f"_topdir {work}",
        "--define", f"_binary_payload w{level}T0.zstdio", str(spec))
    built = next(work.glob("RPMS/x86_64/*.rpm"))
    return Path(shutil.move(built, dist / built.name))


def arch(target, dist, version, level):
    name = f"ember-{version}-1-x86_64.pkg.tar.zst"
    size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file())
    info = target.parent / ".PKGINFO"
    lines = ["pkgname = ember", "pkgbase = ember", f"pkgver = {version}-1", f"pkgdesc = {SUMMARY}",
             f"url = {URL}", f"builddate = {int(time.time())}", "packager = Ember", f"size = {size}",
             "arch = x86_64", "license = BSD-2-Clause", "license = BSD-3-Clause"]
    lines += [f"depend = {name}" for name in ARCH["depend"].split()]
    lines += [f"optdepend = {name.replace(':_', ': ').replace('_', ' ')}"
              for name in ARCH["optdepend"].split()]
    info.write_text("\n".join(lines) + "\n")

    def owner(member):
        member.uid = member.gid = 0
        member.uname = member.gname = "root"
        return member

    with (dist / name).open("wb") as file:
        with subprocess.Popen(["zstd", "-q", "-T0", f"-{level}", "--long=27"], stdin=subprocess.PIPE, stdout=file) as zstd:
            with tarfile.open(fileobj=zstd.stdin, mode="w|", format=tarfile.PAX_FORMAT) as tar:
                tar.add(info, ".PKGINFO", filter=owner)
                tar.add(target / "usr", "usr", filter=owner)
            zstd.stdin.close()
        if zstd.returncode:
            raise SystemExit("zstd failed")
    return dist / name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Package the source build as deb, rpm and Arch packages.")
    parser.add_argument("--version", default="0.1.0")
    parser.add_argument("--out", type=Path, default=ROOT / "src/out/Ember")
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument("--level", type=int, choices=range(1, 20), default=19,
                        help="zstd compression level, lower for quick test packages")
    parser.add_argument("--stage-only", action="store_true")
    options = parser.parse_args()
    if not re.fullmatch(r"\d+(\.\d+)*", options.version):
        parser.error("Use a numeric version such as 0.1.0")
    work = ROOT / "package"
    shutil.rmtree(work, ignore_errors=True)
    target = work / "stage"
    stage(options.out.resolve(), target)
    linked = libraries(target)
    print(f"Staged {target}")
    if not options.stage_only:
        options.dist.mkdir(parents=True, exist_ok=True)
        jobs = [(rpm, linked), (arch,), (deb, linked)]
        with ThreadPoolExecutor() as pool:
            built = [pool.submit(build, target, options.dist, options.version,
                                 options.level, *extra)
                     for build, *extra in jobs]
        for path in (job.result() for job in built):
            print(f"{path} ({path.stat().st_size // 1_000_000} MB)")
