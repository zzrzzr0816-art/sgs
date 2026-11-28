import cv2


class TemplateBackend:
    """Use OpenCV's OpenCL path for template matching where available."""

    def __init__(self):
        self.requested = None
        self.active = 'CPU'
        self.device = None
        self.reason = None
        self.templates = {}

    def select(self, mode):
        if mode == self.requested:
            return
        self.requested = mode
        self.active = 'CPU'
        self.device = None
        self.reason = None
        self.templates.clear()
        if mode == 'CPU':
            return
        try:
            cv2.ocl.setUseOpenCL(True)
            if not cv2.ocl.useOpenCL():
                self.reason = 'OpenCL 不可用'
                return
            device = cv2.ocl.Device_getDefault()
            if not device.type() & cv2.ocl.Device_TYPE_GPU:
                self.reason = 'OpenCL 当前设备不是 GPU'
                return
            self.device = device.name()
            self.active = 'GPU'
        except cv2.error:
            self.reason = 'GPU 初始化失败'

    def match(self, area, template):
        if self.active == 'GPU':
            try:
                key = id(template)
                if key not in self.templates:
                    self.templates[key] = (template, cv2.UMat(template))
                return cv2.matchTemplate(cv2.UMat(area), self.templates[key][1],
                                         cv2.TM_CCOEFF_NORMED).get()
            except cv2.error:
                self.active = 'CPU'
                self.reason = 'GPU 模板匹配失败'
                self.templates.clear()
        return cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED)

    def report(self):
        return {'requested': self.requested, 'active': self.active,
                'device': self.device, 'reason': self.reason}
