# Flexibility Tracker

A companion app for the Mobility & Flexibility Toolkit course. It tracks course progress, builds Phase 1 programs, logs training sessions, times workouts, and records measurements and goals.

This repository holds the app only. The course videos and documents are not included: the desktop app reads them from your own copy of the course download.

## Files

1. `app.py`: the desktop app. A small local server (Python 3, standard library only) that opens the page in its own window and reads the course from the zip.
2. `ui.html`: the whole app page, including the workout timer. It also works on its own in a browser, without `app.py`.
3. `icon.svg`: the app icon.

## Desktop (Ubuntu)

1. Clone or download this repository, for example to `~/Apps/flexibility-tracker`.
2. Put the course zip at `~/Downloads/Matt.Smith.The.Mobility.Flexibility.Toolkit.zip`, or set another path on the Dashboard the first time the app opens.
3. Add the app to the app menu:

   ```bash
   python3 ~/Apps/flexibility-tracker/app.py --install-launcher
   ```

4. Start it from the app menu (*Flexibility Tracker*), or run:

   ```bash
   python3 ~/Apps/flexibility-tracker/app.py
   ```

The window opens in Google Chrome or Chromium if either is installed, otherwise in the default browser. Progress is saved to `~/.local/share/flexibility-tracker/data.json`.

## Phone or another browser

Open https://nick-gardner-au.github.io/flexibility-tracker/ on the phone, then use the browser's *Add to Home Screen* to keep it as an icon. A downloaded `ui.html` also works when opened in a browser. Without `app.py` the page:

1. Keeps its data in that browser only. Each device has its own progress.
2. Has no course videos or documents. Programs, the builders, training, the timer, measurements and goals all work.

## Workout timer

On the **Train** page, start a session and press **⏱ Workout timer**, or **⏱ Time** on one drill. The timer:

1. Runs each drill's tempo (for example `2310`), contract-relax cycles (for example `5c 5r`), holds, cluster reps (`10C`) and final-rep holds (`6 + 10s hold`).
2. Rests between sets for the drill's rest time (the lower figure of a range such as `60-90`), and between drills.
3. Runs left then right for drills ticked **L/R** in the program, with a 15s switch between sides.
4. Ticks each set off in the session log as it finishes.
5. Plays wood-block ticks and voice cues, and keeps the phone screen on while running.

Keys: Space starts or pauses, ← and → move between drills, Esc stops.
