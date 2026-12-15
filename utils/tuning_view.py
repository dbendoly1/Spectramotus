"""
Tuning view (config: tuning_view: true): a small always-on-top window showing
what the detectors see, to help tune config values in the real room.

  grey lines    edge strips (look_left / look_right) and the front area between them
  yellow        movement; numbers = movement pixels in left strip | front | right strip
  green box     face counted as "in front"
  magenta box   tracked hand, with the hand sign MediaPipe sees and its confidence
"""
import cv2

WINDOW = "Spectramotus tuning"
_created = False
FONT = cv2.FONT_HERSHEY_SIMPLEX


def show(frame, presence, faces, gestures):
    global _created
    img = frame.copy()
    h, w = img.shape[:2]

    if presence.mask is not None:
        img[presence.mask > 0] = (0, 255, 255)  # movement in yellow

    strip = max(1, int(presence.side_zone * w))
    for x in (strip, w - strip):
        cv2.line(img, (x, 0), (x, h), (160, 160, 160), 1)
    cv2.putText(img, f"L {presence.left_px} | front {presence.front_px} | R {presence.right_px}",
                (5, 12), FONT, 0.35, (0, 255, 255), 1)

    for x, y, fw, fh in getattr(faces, "faces", []):
        cv2.rectangle(img, (x, y), (x + fw, y + fh), (0, 255, 0), 1)

    box = getattr(gestures, "hand_box", None)
    if box:
        x, y, bw, bh = (int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h))
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (255, 0, 255), 1)
        sign = getattr(gestures, "last_sign", None)
        if sign:
            cv2.putText(img, f"{sign[0] or '?'} {sign[1]:.2f}", (x, max(10, y - 3)), FONT, 0.35, (255, 0, 255), 1)

    if presence.in_front:
        status = "IN FRONT"
    elif presence.front_clear:
        status = "front clear (looks allowed)"
    else:
        status = "front busy"
    cv2.putText(img, status, (5, h - 6), FONT, 0.4, (255, 255, 255), 1)

    cv2.imshow(WINDOW, cv2.resize(img, (w * 2, h * 2), interpolation=cv2.INTER_NEAREST))
    if not _created:
        cv2.setWindowProperty(WINDOW, cv2.WND_PROP_TOPMOST, 1)  # stay above the fullscreen portrait
        _created = True
    cv2.waitKey(1)


def close():
    if _created:
        cv2.destroyWindow(WINDOW)
