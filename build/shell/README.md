# Standalone Ash prototype

`ember_shell` starts Ash, a compositor and Exo in one process. It has no Chrome
browser main function, browser profile, extension host or Google login flow.
The existing Linux session script supplies a private Wayland socket, a desktop
entry catalog and icons. The Ash app grid and name search send selections back
to the session's GIO helper. Applications are enumerated at login.

## Build and run

Use the [Chromium checkout](../README.md) and Debian runtime prerequisites.
On a new machine run `bash fetch.sh` and `bash build/sync.sh` from the repository
root first. No full Chrome build is required. Then run in Debian:

```sh
bash build/shell/run.sh
cat ~/ember-build/shell.status
tail -n 30 ~/ember-build/shell.log
bash build/shell/preview.sh
```

Use another terminal to check status during a build. Set `EMBER_SHELL_JOBS` to
override the default of two jobs. Repeating the build command reuses completed
work. The script uses `out/EmberShell` and keeps the browser build in `out/Ember`
separate. It synchronizes the [repository sources](../README.md#source-layout)
into the pinned checkout. Edit [the entry point](../../src/ember/main.cc)
and [Ash](../../src/ash) directly.
Both GN options default to false in the normal build.

The build checks include dependencies, inspects the Ninja commands for browser
and engine dependencies, then compiles and runs the Xvfb smoke test. A status
of `passed` means the standalone binary reached the desktop, ran a local app
from Ash search and passed the other session checks. Close the preview with
Ctrl+Alt+Shift+Q. The preview uses its own Ember configuration directory.

## Scope

This is a development harness. Chromium's Ash test support supplies in-memory
preferences, a guest session, simulated system services and a software graphics
context. The shell opts into native input, displays Ember's wallpaper directly
through the PNG codec and restricts privileged Exo operations. The optional
test image decoder and extension-based JavaScript accessibility automation are
excluded. Shared Chromium utilities remain, including Blink common types and
V8's base support library. Native accessibility still needs runtime testing.

Use only with a disposable account and trusted local apps. Screen locking,
power controls and login security are not implemented by the prototype. The
production installer still targets the working snapshot.
