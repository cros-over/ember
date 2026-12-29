import re
import subprocess


blocked = re.compile(
    rb" -c ../../(?:chrome/browser/|chrome/app/|v8/src/(?:compiler|execution|interpreter)/"
    rb"|third_party/blink/renderer/(?:core|modules)/)"
    rb"|(?:^|[ /])lib(?:chrome|v8|blink_core|blink_modules|blink_controller)\.so(?:\s|$)"
)
count = 0
entry = False
with subprocess.Popen(
    ["third_party/ninja/ninja", "-C", "out/EmberShell", "-t", "commands", "ember_shell"],
    stdout=subprocess.PIPE,
) as process:
    for line in process.stdout:
        match = blocked.search(line)
        if match:
            process.terminate()
            raise SystemExit(f"Browser dependency found: {match.group().decode()}")
        entry |= b"../../ember/main.cc" in line
        count += 1
if process.returncode or not entry:
    raise SystemExit("Could not verify the shell build graph")
print(f"Checked {count} build commands for Chrome, Blink renderer and V8 engine dependencies.")
