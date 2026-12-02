# Tests inside Hiero

The tests in `tests/hiero` run in a real Hiero session, because they
render with Hiero's exporter. Hiero has no terminal mode, so a Hiero
window opens while they run. They are not part of CI: they need a Hiero
licence and a display.

## Run

Run it with the AYON launcher, so Hiero gets the AYON environment: the
ayon-core of the launcher, and the `oiiotool` and `ffmpeg` it provides.

```shell
/path/to/ayon run tests/run_hiero_tests.py
/path/to/ayon run tests/run_hiero_tests.py --app /Applications/Nuke16.1v1
/path/to/ayon run tests/run_hiero_tests.py -- tests/hiero/test_render_track_item.py -k handles
```

The parity tests (`test_same_frames_as_original_*`) need an ayon-core with
`CollectOTIOProductResources`. They are skipped when the launcher's
ayon-core is older: pass `--core` with a newer checkout.

A plain `python tests/run_hiero_tests.py` works too, with the tools below
found on your own.

Arguments after `--` go to pytest. The exit code is pytest's.

What the runner needs:

- **Hiero**: `--app` (a Nuke executable, `.app` bundle or install folder),
  `AYON_HIERO_EXECUTABLE`, or the newest Nuke 16/17 in the usual install
  folder. Tested with Hiero 16.1 and 17.0.
- **ayon-core**: `--core`, `AYON_CORE_ROOT`, the launcher's ayon-core
  (`ayon run`), or an `ayon-core` checkout next to this repository (or
  next to a parent folder, for worktrees).
- **uv**: installs `requirements-hiero.txt` into `tests/.deps/` for the
  Python of the Hiero build, again when the file changes.
- **oiiotool**, **ffmpeg** and **ffprobe**: make the test media, read
  pixels back and count movie frames. Taken from `OIIOTOOL`, `FFMPEG` and
  `FFPROBE`, then from ayon-core's `get_oiio_tool_args` /
  `get_ffmpeg_tool_args` (with `ayon run` the launcher's tools, usually
  not on `PATH`), then from `PATH`. The runner prints which ones it uses;
  tests that miss a tool are skipped.

## How it works

`run_hiero_tests.py` starts `Nuke --hiero -q --script
tests/hiero/bootstrap.py`. The bootstrap adds the paths from
`HIERO_TEST_PATHS` to `sys.path`, runs pytest with the arguments from
`HIERO_PYTEST_ARGS` (Nuke takes some flags after `--script` as its own),
writes pytest's output to the log the runner prints, stops the Frame
Server and writes pytest's exit code to a result file. The runner ends
Hiero when the file appears (an exit from inside Hiero made Nuke 17.0 on
Windows report a crash) and returns that exit code.

While the tests run, Hiero's own UI does not answer (they run on its main
thread). A small "AYON Hiero tests" window, made of ayon-core's AYON
widgets (ayon-core 1.10.4 and newer), stays in front of Hiero and shows
which test runs and how many failed; the terminal prints each result as
it comes.

The runner starts Hiero with Nuke's `nuke-default` OCIO config, whatever
`OCIO` is set to: the tests use its `sRGB` and `Gamma` colorspaces, and
Nuke 17 starts with an ACES 2.0 config that has none of them.

The test media is an EXR sequence 1001-1100 whose red channel holds
`(frame - 1000) / 1000`, so tests check which source frame was rendered
into which output frame (`source_frame` fixture). A JUnit report goes to
`tests/.results/`.
