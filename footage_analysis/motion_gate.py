import cv2

KERNEL = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))


class MotionGate:
    def __init__(self, settings, watch_mask, frame_width, frame_height):
        self.width = min(settings["width"], frame_width)
        self.height = max(1, round(frame_height * self.width / frame_width))
        self.mask = cv2.resize(watch_mask, (self.width, self.height), interpolation=cv2.INTER_NEAREST)
        self.min_pixels = max(4, settings["min_area"] * self.width * self.height)
        self.subtractor = cv2.createBackgroundSubtractorMOG2(
            history=settings["history"], varThreshold=settings["var_threshold"], detectShadows=False
        )

    def __call__(self, frame):
        small = cv2.resize(frame, (self.width, self.height), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        foreground = self.subtractor.apply(cv2.GaussianBlur(gray, (5, 5), 0))
        foreground = cv2.bitwise_and(foreground, self.mask)
        foreground = cv2.morphologyEx(foreground, cv2.MORPH_OPEN, KERNEL)
        return cv2.countNonZero(foreground) >= self.min_pixels
