"""Network display transform only: zoom/pan never alter source coordinates."""
from dataclasses import dataclass
import math


@dataclass
class NetViewport:
    zoom: float = 1.0
    pan_x: float = 0.0
    pan_y: float = 0.0
    scale: float = 1.0
    center_x: float = 0.0
    center_y: float = 0.0
    width: float = 1.0
    height: float = 1.0

    def reset(self):
        self.zoom = 1.0
        self.pan_x = self.pan_y = 0.0

    def configure(self, bounds, width, height):
        x0, y0, x1, y1 = bounds
        self.center_x, self.center_y = (x0+x1)/2, (y0+y1)/2
        self.width, self.height = width, height
        self.scale = max(.001, min(max(1, width-68) / (max(x1-x0, .2)*1.16),
                                    max(1, height-68) / (max(y1-y0, .2)*1.16))) * self.zoom

    def screen(self, x, y):
        return (self.width/2 + (x-self.center_x)*self.scale+self.pan_x,
                self.height/2 - (y-self.center_y)*self.scale+self.pan_y)

    def world(self, x, y):
        return (self.center_x+(x-self.width/2-self.pan_x)/self.scale,
                self.center_y-(y-self.height/2-self.pan_y)/self.scale)

    def zoom_by(self, factor, anchor=None):
        if not math.isfinite(factor) or factor <= 0:
            return
        zoom = min(64.0, max(.1, self.zoom*factor))
        ratio = zoom/self.zoom
        ax, ay = anchor or (self.width/2, self.height/2)
        self.pan_x = ax-self.width/2-(ax-self.width/2-self.pan_x)*ratio
        self.pan_y = ay-self.height/2-(ay-self.height/2-self.pan_y)*ratio
        self.scale *= ratio
        self.zoom = zoom

    def pan_by(self, dx, dy):
        self.pan_x += dx
        self.pan_y += dy
