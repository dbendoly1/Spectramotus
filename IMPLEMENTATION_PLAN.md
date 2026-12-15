# Spectramotus Interactive NPC Plan

## Goals

- Detect a person entering the left or right side of the camera view.
- Detect a hand wave.
- Detect a closed fist and trigger a `leave_return` clip.
- Retain lightweight presence/lingering behavior as a fallback.
- Play several idle clips randomly while a person is present and no reaction is playing.
- Keep MediaPipe optional so the project can remain usable on weaker hardware.

## Final Trigger Map

| Trigger | Meaning | Clip key | Detection method |
|---|---|---|---|
| `presence` | Person enters any view | `presence` | Existing presence detector |
| `linger` | Person remains for configured time | `linger` | Existing presence detector |
| `look_left` | Person enters or moves to left view | `look_left` | Zone/person tracking |
| `look_right` | Person enters or moves to right view | `look_right` | Zone/person tracking |
| `wave` | User hand waves | `wave` | MediaPipe landmarks plus temporal filtering |
| `leave_return` | User closes a fist | `leave_return` | MediaPipe `Closed_Fist` plus temporal filtering |
| Idle | Person present, no gesture | Random idle clip | NPC state machine |

The `leave_return` clip must show the portrait leaving the frame, waiting several seconds, and returning.

## Architecture

```text
Camera capture
  -> Optional downscaled detection frame
  -> Presence detector
  -> Optional left/right zone detector
  -> Optional MediaPipe gesture detector
  -> Detection event queue
  -> NPC state machine
  -> Clip manager / VLC playback
  -> Idle clip scheduler
```

Detection and playback should remain separate concerns:

- Detectors return events, not clips.
- The state machine decides whether an event is accepted.
- The media manager accepts only a clip key and queue request.
- Detection pauses while a reaction or idle clip is playing.

## Implementation phases

### Phase 1: Refactor trigger handling

1. Define a small detection event structure with `kind`, `confidence`, and `timestamp`.
2. Add a central state machine around existing `presence`, `linger`, and `wave` triggers.
3. Prevent multiple clips from being started by one continuous detector result.
4. Preserve the existing cooldown behavior, but make cooldowns gesture-specific.
5. Keep `MediaManager.play()` as the playback interface.

Acceptance criteria:

- A positive frame produces at most one event.
- Repeating the same detected condition does not replay a clip.
- Playback remains non-blocking.
- Camera processing resumes correctly after a clip ends.

### Phase 2: Add left/right entry detection

1. Split the camera frame into left and right regions.
2. Track a person-sized foreground region using the existing MOG2 detector or a more accurate person model.
3. Track transitions:
   - Outside to left => `look_left`
   - Outside to right => `look_right`
   - Left to right and right to left should use the chosen product behavior consistently.
4. Require stable presence in a zone for 500–1000 ms.
5. Reset zone-entry state after the person leaves.

Initial implementation can use motion centroid/foreground area. MediaPipe pose is a later upgrade if zone detection needs better accuracy.

Acceptance criteria:

- One entry triggers one clip.
- Walking through the room does not trigger dozens of clips.
- Clips do not start during idle/reaction playback.

### Phase 3: Add native Python MediaPipe

1. Add a separate `detectors/mediapipe_gestures.py`.
2. Bundle a local `gesture_recognizer.task` model.
3. Initialize the recognizer once, not once per frame.
4. Add MediaPipe to `requirements.txt` and pin a tested compatible version.
5. Use `RunningMode.VIDEO` and monotonic timestamps.
6. Request at most one hand.
7. Feed RGB frames to MediaPipe without retaining or saving camera images.

Suggested initial settings:

- Camera capture: 640×480
- Detection frame: 320×240 or 640×360
- Detection rate: 8–12 FPS
- CPU delegate unless benchmarking proves otherwise
- One hand

Add a configuration switch:

```yaml
detection:
  mediapipe_enabled: true
  legacy_wave_enabled: true
  mediapipe_frame_width: 320
  mediapipe_frame_height: 240
  mediapipe_frame_rate: 10
```

### Phase 4: Implement temporal gesture filtering

Wave:

- Require an open palm or strong `Open_Palm` classification.
- Track palm/wrist horizontal movement across 1–2 seconds.
- Require an out-and-back reversal or clear oscillation.
- Require at least three valid open-palm samples.
- Apply a brief neutral/release state before repeating.

Fist:

- Require `Closed_Fist` confidence above the configured threshold.
- Hold the fist for 250–400 ms.
- Require a release period of 500–800 ms before accepting another fist.
- Map acceptance directly to `leave_return`.

Acceptance criteria:

- Holding a fist for several seconds does not replay the clip repeatedly.
- Lowering or releasing the hand allows another reaction later.
- Brief hand tracking dropouts do not immediately cancel a valid gesture.

### Phase 5: Add idle NPC behavior

1. Store a list of idle clips in `config.yaml`.
2. Randomize the idle clip selection without repeating the immediately previous clip.
3. Start idle playback after person presence and a configurable quiet period.
4. Stop idle scheduling while a gesture, left/right, or presence reaction is active.
5. Cancel or replace a pending idle clip when a higher-priority gesture arrives.

Example configuration shape:

```yaml
clips:
  presence: assets/presence.mp4
  linger: assets/linger.mp4
  look_left: assets/look_left.mp4
  look_right: assets/look_right.mp4
  wave: assets/wave.mp4
  leave_return: assets/leave_return.mp4

idle_clips:
  - assets/idle/idle_01.mp4
  - assets/idle/idle_02.mp4
  - assets/idle/idle_03.mp4

idle:
  delay_seconds: 8
  allow_repeat: false
```

Acceptance criteria:

- Idle clips contain no repeated clip back-to-back.
- Idle playback does not reactivate presence or linger detections.
- A gesture interrupting idle playback stops or settles idle cleanly.

### Phase 6: Media Manager cleanup

1. Ensure VLC remains the preferred playback path.
2. Keep OpenCV playback as fallback only.
3. Prefer hardware-compatible video codecs and consistent resolutions.
4. Ensure `busy_event` is set before clip playback and cleared after completion.
5. Prevent the queue from filling with stale trigger requests.
6. Add clip duration/fade metadata if the clips need seamless returns to the base image.

## Performance and Pi 5 bottlenecks

### CPU

The largest risk is running all systems concurrently:

- Camera capture
- Presence subtraction
- Hand landmark inference
- Zone tracking
- Video decoding
- Display compositing

Mitigation:

- Pause all detection during clip playback.
- Run MediaPipe at 8–10 FPS instead of capture FPS.
- Use 320×240 for gesture inference.
- Keep one hand enabled.
- Keep legacy detection separate and disable it when MediaPipe is active.

### Memory

- Do not preload all idle clips.
- VLC and MediaPipe should be benchmarked together before finalizing deployment hardware.
- Avoid launching MediaPipe as another browser or server process.

### Video

- VLC hardware decode should remain preferred.
- Transcode clips to one consistent resolution and codec.
- Avoid Python `cv2.resize`/`cv2.waitKey` frame loops during normal playback.
- Test dropped frames and clip duration while MediaPipe is temporarily enabled.

### Camera

- Prefer native Picamera2 BGR888/RGB888 output.
- Avoid repeated BGR/RGB conversion on every frame.
- Keep display resolution independent of detection resolution.
- Benchmark 640×480 and 640×360 capture.

## Recommended testing sequence

1. Baseline idle and clip playback with no detection.
2. Presence-only mode.
3. Presence plus left/right zone mode.
4. Legacy wave mode.
5. MediaPipe wave mode.
6. MediaPipe fist mode.
7. Continuous idle scheduling.
8. Gesture interrupting idle playback.
9. Full 30-minute soak test.

Record:

- Average and maximum inference time
- Detection FPS
- Frame drop count
- RAM use
- False-positive count
- Missed gesture count
- Time from gesture to clip first frame

## Deployment strategy

- `Pi 5`: primary implementation and benchmark target.
- `Pi 4`: acceptable fallback target if 640×360 or 320×240 is used.
- `Pi 3B+`: legacy/OpenCV-only mode; MediaPipe should remain optional and disabled unless benchmarks prove acceptable.
- `No network`: package the Python environment, model, clips, VLC libraries, and configuration locally.

## Definition of done

- Left/right entry produces exactly one correct clip.
- Wave produces exactly one correct clip and supports release/re-trigger behavior.
- Closed fist produces exactly one `leave_return` clip.
- Idle clips cycle randomly without immediate repetition.
- Playback pauses detection and returns to the base state cleanly.
- MediaPipe can be enabled or disabled from configuration.
- Benchmark results meet the accepted Pi 5 performance target with no stalled or stuttering clips.
