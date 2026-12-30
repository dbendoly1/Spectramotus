# How the portrait behaves

What triggers each clip, and which `config.yaml` setting controls it.

## What plays when

| Situation | What plays | Settings |
|---|---|---|
| **Someone in front** – a face, about 1 m or closer, seen for half a second | Idle clips, cycling in shuffled order (all before any repeats, never the same twice in a row), a short pause between them, until the person leaves | `presence.arrive_seconds`, `presence.leave_seconds`, `presence.min_face_score`, `presence.min_face_width`, `idle.pause_seconds` |
| **Walking away / passing by** – movement in the thin strip at the left or right edge while the front is clear (no face, almost no movement in the middle 90%) | `look_left` / `look_right`, once per visit to that edge | `presence.side_zone`, `presence.side_min_pixels`, `presence.front_max_pixels`, `presence.side_settle_seconds` |
| **Wave** – a hand moving out and back that looks like an open palm in at least a couple of frames | A wave clip | `gestures.wave_*`, `gestures.min_gesture_score` |
| **Thumbs up** – held for a moment | A thumbs-up clip; if the character has none, a wave or gesture clip | `gestures.hold_gestures`, `gestures.hold_seconds`, `clip_fallbacks` |

## Timing rules

- **Clips are never cut short.** A wave, thumbs up or look detected during an idle clip waits and
  plays right after the idle – only if it still makes sense then (gestures: someone is still in
  front; looks: nobody is in front). Only one reaction waits: thumbs up beats wave beats looks.
- **Quiet gap after reactions:** after a wave, thumbs-up or look clip, detection pauses for
  `clip_gap_seconds` (3 s), so reactions don't play back to back.
- **One reaction per gesture:** holding a thumbs up or waving on and on doesn't replay the clip –
  the hand has to drop for `gestures.release_seconds` first.
- **Detection load:** detection is off during reaction clips and the gap after them, runs at
  `frame_rate` (10/s) otherwise, and at `idle_frame_rate` (5/s) during idle clips – or not at all
  during idles with `detect_during_idle: false`.

## Characters

A character is a `spectramotus` folder at the top of a USB drive:
`base*.jpg` (still image between clips) plus `idle*.mp4`, `look_left*.mp4`, `look_right*.mp4`,
`wave*.mp4`, `thumbs_up*.mp4`, `gesture*.mp4`. Any file named `<name>.mp4` or `<name>_<anything>.mp4`
belongs to that clip type (e.g. `wave_both_hands.mp4`), so keep old/test clips off the drive.
Restart the app after swapping drives. (Without a drive the app falls back to a project `assets/`
folder, which no longer exists, so in practice the drive is required.)

Encode all clips at the same resolution and codec. The Pi 5 has no hardware H.264 decoder; if
playback stutters, re-encode at the screen's resolution or as H.265.

## Tuning

Set `tuning_view: true` to open a small window showing the edge strips, movement (yellow) with
pixel counts for left | front | right, faces (green), and the tracked hand with the sign
MediaPipe sees and its confidence (magenta). The log shows dropped video frames after each clip
and the average detection time once a minute.
