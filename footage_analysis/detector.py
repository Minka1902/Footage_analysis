from dataclasses import dataclass

CLASS_GROUPS = {
    "person": [0],
    "vehicle": [1, 2, 3, 5, 7],
    "animal": [14, 15, 16, 17, 18, 19, 20, 21, 22, 23],
}
GROUP_OF_CLASS = {class_id: group for group, ids in CLASS_GROUPS.items() for class_id in ids}


@dataclass(slots=True)
class Detection:
    track_id: int | None
    group: str
    label: str
    confidence: float
    box: tuple


class Detector:
    def __init__(self, settings, groups):
        from ultralytics import YOLO

        self.model = YOLO(settings["model"], task="detect")
        self.device = None if settings["device"] == "auto" else settings["device"]
        self.imgsz = settings["imgsz"]
        self.confidence = settings["confidence"]
        self.min_box_area = settings["min_box_area"]
        self.class_ids = sorted(class_id for group in groups for class_id in CLASS_GROUPS[group])
        self.persist = False

    def reset(self):
        self.persist = False

    def __call__(self, frame):
        result = self.model.track(
            frame,
            persist=self.persist,
            tracker="bytetrack.yaml",
            classes=self.class_ids,
            conf=self.confidence,
            imgsz=self.imgsz,
            device=self.device,
            verbose=False,
        )[0]
        self.persist = True
        boxes = result.boxes
        if boxes is None or len(boxes) == 0:
            return []
        height, width = frame.shape[:2]
        min_area = self.min_box_area * width * height
        coords = boxes.xyxy.cpu().numpy()
        classes = boxes.cls.cpu().numpy().astype(int)
        scores = boxes.conf.cpu().numpy()
        ids = boxes.id.cpu().numpy().astype(int) if boxes.id is not None else [None] * len(coords)
        names = result.names
        detections = []
        for (x1, y1, x2, y2), class_id, score, track_id in zip(coords, classes, scores, ids):
            if (x2 - x1) * (y2 - y1) < min_area:
                continue
            detections.append(
                Detection(
                    None if track_id is None else int(track_id),
                    GROUP_OF_CLASS[class_id],
                    names[class_id],
                    float(score),
                    (int(x1), int(y1), int(x2), int(y2)),
                )
            )
        return detections
