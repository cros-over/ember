import argparse
import hashlib
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "src"
ROOT = Path(os.environ.get("EMBER_BUILD_ROOT", Path.home() / "ember-build")).resolve()
CHECKOUT = ROOT / "src"
LINK = "ash/webui/camera_app_ui/resources/cca"
HEADER = "chrome/browser/ash/remote_apps/ember_launch.h"
TERMINAL = "chrome/browser/ash/system_web_apps/apps/terminal_source.cc"
POWER = "chromeos/dbus/power/fake_power_manager_client.cc"
SETTINGS = (
    "chrome/browser/resources/ash/settings/device_page/ember_device_page.html",
    "chrome/browser/resources/ash/settings/device_page/ember_device_page.ts",
    "chrome/browser/ui/webui/ash/settings/pages/device/BUILD.gn",
    "chrome/browser/ui/webui/ash/settings/pages/device/device_section.cc",
    "chrome/browser/ui/webui/ash/settings/pages/device/ember_devices_handler.cc",
    "chrome/browser/ui/webui/ash/settings/pages/device/ember_devices_handler.h",
    "chrome/browser/ui/webui/ash/settings/pages/device/inputs_section.cc",
    "chrome/browser/resources/ash/settings/os_languages_page/input_page.html",
    "chrome/browser/resources/ash/settings/os_languages_page/input_page.ts",
    "chrome/browser/ui/webui/ash/settings/pages/printing/printing_section.cc",
    "chrome/browser/resources/ash/settings/common/ember_connections.ts",
    "chrome/browser/resources/ash/settings/internet_page/ember_network_page.html",
    "chrome/browser/resources/ash/settings/internet_page/ember_network_page.ts",
    "chrome/browser/resources/ash/settings/main_page_container/main_page_container.html",
    "chrome/browser/resources/ash/settings/main_page_container/main_page_container.ts",
    "chrome/browser/resources/ash/settings/os_bluetooth_page/ember_bluetooth_page.html",
    "chrome/browser/resources/ash/settings/os_bluetooth_page/ember_bluetooth_page.ts",
    "chrome/browser/ui/webui/ash/settings/pages/internet/BUILD.gn",
    "chrome/browser/ui/webui/ash/settings/pages/internet/ember_connections_handler.cc",
    "chrome/browser/ui/webui/ash/settings/pages/internet/ember_connections_handler.h",
    "chrome/browser/ui/webui/ash/settings/pages/internet/internet_section.cc",
    "chrome/browser/resources/ash/settings/BUILD.gn",
    "chrome/browser/resources/ash/settings/common/load_time_booleans.ts",
    "chrome/browser/resources/ash/settings/os_people_page/ember_profile_card.html",
    "chrome/browser/resources/ash/settings/os_people_page/ember_profile_card.ts",
    "chrome/browser/resources/ash/settings/os_people_page/os_people_page.html",
    "chrome/browser/resources/ash/settings/os_people_page/os_people_page.ts",
    "chrome/browser/resources/ash/settings/os_settings_menu/os_settings_menu.ts",
    "chrome/browser/resources/ash/settings/os_settings_routes.ts",
    "chrome/browser/ui/webui/ash/settings/pages/people/BUILD.gn",
    "chrome/browser/ui/webui/ash/settings/pages/people/ember_profile_handler.cc",
    "chrome/browser/ui/webui/ash/settings/pages/people/ember_profile_handler.h",
    "chrome/browser/ui/webui/ash/settings/pages/people/people_section.cc",
    "chrome/browser/ui/webui/ash/settings/pages/about/about_section.cc",
    "chrome/browser/resources/ash/settings/os_about_page/os_about_page.html",
    "chrome/browser/resources/ash/settings/os_about_page/os_about_page.ts",
)
FILES = (
    "chrome/browser/ash/exo/chrome_security_delegate.cc",
    "chrome/browser/ash/login/session/chrome_session_manager.cc",
    "chrome/browser/ash/system_web_apps/system_web_app_manager.cc",
    "ui/file_manager/file_manager/common/js/file_type.ts",
    "ui/file_manager/file_manager/foreground/css/file_types.css",
    "ui/file_manager/file_manager/foreground/js/constants.ts",
    "ui/file_manager/file_manager/widgets/xf_icon.ts",
    "chrome/browser/ash/extensions/file_manager/private_api_file_system.cc",
    "chrome/browser/ash/file_manager/volume_manager.cc",
    "chrome/browser/ash/file_manager/volume.cc",
    "chrome/browser/ash/file_manager/volume.h",
    "chrome/browser/ash/file_manager/file_manager_string_util.cc",
    "chromeos/ash/components/file_manager/path_util.cc",
    "ui/events/x/x11_event_translation.cc",
    "ui/ozone/platform/x11/x11_keyboard_layout_engine.cc",
    "ui/ozone/platform/x11/x11_keyboard_layout_engine.h",
    "ui/file_manager/file_manager/state/ducks/navigation.ts",
    "ui/file_manager/file_manager/state/ducks/volumes.ts",
    "ui/file_manager/file_manager/state/ducks/all_entries.ts",
    "chrome/browser/ash/extensions/default_app_order.cc",
    "chrome/browser/ash/file_manager/file_tasks.cc",
    "content/browser/file_system_access/file_system_access_manager_impl.cc",
    "chrome/browser/chrome_content_browser_client.cc",
    "chrome/browser/ash/system_web_apps/apps/BUILD.gn",
    "chrome/browser/ash/system_web_apps/apps/text_editor_system_web_app_info.cc",
    "chrome/browser/ash/system_web_apps/apps/text_editor_system_web_app_info.h",
    "chrome/browser/ui/webui/ash/config/BUILD.gn",
    "chrome/browser/ui/webui/ash/config/ash_web_ui_config_manager.cc",
    "chrome/browser/web_applications/policy/app_service_web_app_policy.cc",
    "chrome/chrome_paks.gni",
    "chromeos/ash/components/system_web_apps/system_web_app_type.h",
    "chromeos/ash/experiences/system_web_apps/types/proto/system_web_app_data.proto",
    "tools/gritsettings/resource_ids.spec",
)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=CHECKOUT).decode().strip()


def inputs():
    files = {}
    for tree in ("ash", "chrome/browser/ash/remote_apps", "ui/aura/test",
                 "ui/accessibility/platform", "gpu/command_buffer/service", "ember"):
        for directory, dirs, names in os.walk(SOURCE / tree):
            dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
            for name in names:
                path = Path(directory) / name
                files[path.relative_to(SOURCE).as_posix()] = path
    files[HEADER] = SOURCE / "ember/ember_launch.h"
    for name in (TERMINAL, POWER, *SETTINGS, *FILES):
        files[name] = SOURCE / name
    return files


def blob(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()


def read(path):
    return os.fsencode(os.readlink(path)) if path.is_symlink() else path.read_bytes()


def sync(check):
    revision = (HERE / "revision").read_text().strip()
    if git("rev-parse", "HEAD") != revision:
        raise SystemExit(f"Expected Chromium {revision}")
    originals = {}
    for line in git("ls-tree", "-r", "HEAD", "--", "ash", "chrome/browser/ash/remote_apps",
                    "ui/aura/test", "ui/accessibility/platform",
                    "gpu/command_buffer/service/shared_memory_region_wrapper.cc",
                    TERMINAL, POWER, *SETTINGS, *FILES).splitlines():
        info, name = line.split("\t", 1)
        mode, _, digest = info.split()
        originals[name] = (mode, digest)
    files = inputs()
    missing = {p for p in originals if p.startswith("ash/")} - files.keys()
    if missing:
        raise SystemExit(f"Incomplete Ash source tree. Missing {min(missing)}")
    state = ROOT / "ember-sources.json"
    previous = json.loads(state.read_text()) if state.exists() else {}

    def inspect(name):
        src, dest = files[name], CHECKOUT / name
        data = read(src)
        if name == LINK:
            if data != b"utils/cca.py" or not dest.is_symlink() or read(dest) != data:
                raise SystemExit(f"Unexpected camera utility link: {dest}")
            return name, None, False
        if src.is_symlink() or dest.is_symlink() or not dest.resolve().is_relative_to(CHECKOUT):
            raise SystemExit(f"Unexpected source path: {name}")
        mode, original = originals.get(name, ("100644", None))
        current = read(dest) if dest.exists() else None
        changed = data != current
        if changed and current is not None and blob(current) not in (original, previous.get(name)):
            raise SystemExit(f"Local checkout edit would be overwritten: {name}")
        digest = blob(data)
        return name, digest if digest != original else None, changed

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(inspect, files))
    changes = [name for name, _, changed in results if changed]
    if check and changes:
        raise SystemExit(f"{len(changes)} source files differ, starting with {changes[0]}")
    if not check:
        for name in changes:
            dest = CHECKOUT / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(files[name].read_bytes())
            dest.chmod(0o755 if originals.get(name, ("",))[0] == "100755" else 0o644)
        state.write_text(json.dumps({n: d for n, d, _ in results if d}, sort_keys=True))
    print(f"Verified {len(results)} source paths, updated {len(changes)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    sync(parser.parse_args().check)
