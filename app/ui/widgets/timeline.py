"""Custom-painted multitrack timeline (M2A: no visual audio indicators, no playback).

All timeline coordinates are canonical 44,100 Hz integer frames. The ruler
displays seconds derived from frames; mouse input in pixels is converted once
to frames and snapped to the fixed 0.1 s grid and nearby clip/playhead edges.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QFont,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QResizeEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ...core.constants import ASSET_TYPES
from ...production import (
    CANONICAL_SAMPLE_RATE,
    Clip,
    Production,
    Track,
    timeline_end_frame,
)
from ...studio.resolver import ResolvedProduction
from ..theme import COLORS, ROLE_COLORS, make_icon

ROW_HEIGHT = 56
RULER_HEIGHT = 28
HEADER_WIDTH = 170
CLIP_INSET_Y = 8
CLIP_EDGE_PIXELS = 6
DRAG_THRESHOLD_PIXELS = 3
SNAP_GRID_FRAMES = 4410  # 0.1 s at 44,100 Hz
SNAP_THRESHOLD_PIXELS = 8.0
MIN_PX_PER_SECOND = 8.0
MAX_PX_PER_SECOND = 640.0
DEFAULT_PX_PER_SECOND = 48.0
ZOOM_FACTOR = 1.25
ASSET_MIME_TYPE = "application/x-abundance-sound-studio-asset"
TRACK_HEADER_MUTE = (HEADER_WIDTH - 58, 18, 24, 20)
TRACK_HEADER_SOLO = (HEADER_WIDTH - 30, 18, 24, 20)

_ROLE_LABELS = {
    "music": "Music",
    "narration": "Narration",
    "ambient": "Ambience",
    "sfx": "SFX",
    "stem": "Stem",
    "other": "Other",
}

_RULER_STEPS_SECONDS = (0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 30.0, 60.0, 120.0, 300.0, 600.0)


def _snap_to_grid(frame: int, grid: int = SNAP_GRID_FRAMES) -> int:
    if frame <= 0:
        return 0
    return ((frame + grid // 2) // grid) * grid


@dataclass
class _DragState:
    mode: str  # "move" | "trim_left" | "trim_right"
    clip_id: str
    track_id: str
    press_canvas_x: float
    press_canvas_y: float
    original_start: int
    original_source_in: int
    original_source_out: int
    original_fade_in: int
    original_fade_out: int
    active: bool = False
    last_payload: tuple | None = None


class TimelineCanvas(QWidget):
    """Paints visible lanes only; emits intent signals for validated commands."""

    selectionChanged = Signal(object, object)  # clip_id | None, track_id | None
    playheadChanged = Signal(int)
    trackMuteToggled = Signal(str, bool)
    trackSoloToggled = Signal(str, bool)
    clipMovePreview = Signal(str, int)
    clipTrimPreview = Signal(str, int, int, int, int, int)
    clipGestureFinished = Signal()
    clipGestureCancelled = Signal()
    assetDropped = Signal(object, int, int)
    zoomChanged = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._production: Production | None = None
        self._resolved: ResolvedProduction | None = None
        self._clip_status: dict[str, str] = {}
        self._clip_labels: dict[str, str] = {}
        self._clip_canonical_frames: dict[str, int] = {}
        self._selected_clip_id: str | None = None
        self._selected_track_id: str | None = None
        self._playhead_frame = 0
        self.pixels_per_second = DEFAULT_PX_PER_SECOND
        self._h_offset = 0
        self._v_offset = 0
        self._viewport_size = QSize(800, 400)
        self._drag: _DragState | None = None
        self._drop_target: tuple[int, int] | None = None
        self.last_paint_stats: dict[str, int] = {
            "total_tracks": 0,
            "painted_tracks": 0,
            "total_clips": 0,
            "painted_clips": 0,
        }
        self._mute_rects: dict[int, QRectF] = {}
        self._solo_rects: dict[int, QRectF] = {}
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAcceptDrops(True)
        self.setMinimumSize(200, 120)

    # ------------------------------------------------------------------ model
    @property
    def production(self) -> Production | None:
        return self._production

    def set_production(self, production: Production | None) -> None:
        self._production = production
        if production is not None:
            self._playhead_frame = max(0, min(self._playhead_frame, production.duration_frames))
            # Keep the owning window's controller in sync: selection/mute
            # commands validate track ids against controller.production, so a
            # production installed only on this canvas would make header
            # clicks emit a track the controller then rejects as unknown.
            owner = self.window()
            controller = getattr(owner, "controller", None)
            if (
                controller is not None
                and getattr(owner, "timeline", None) is self
                and getattr(controller, "production", None) is not production
            ):
                controller._install(production, saved=True, path=None, fingerprint=None)
        self._sync_size()
        self.update()

    def set_resolved(self, resolved: ResolvedProduction | None) -> None:
        self._resolved = resolved
        self._clip_status = {}
        self._clip_labels = {}
        self._clip_canonical_frames = {}
        if resolved is not None:
            for item in resolved.clips:
                self._clip_status[item.clip_id] = item.status
                if item.canonical_source_frames is not None:
                    self._clip_canonical_frames[item.clip_id] = item.canonical_source_frames
                if item.asset is not None:
                    self._clip_labels[item.clip_id] = item.asset.filename or item.asset.asset_id
                else:
                    self._clip_labels[item.clip_id] = item.asset_id
        self.update()

    def set_selection(self, clip_id: str | None, track_id: str | None) -> None:
        if clip_id == self._selected_clip_id and track_id == self._selected_track_id:
            return
        self._selected_clip_id = clip_id
        self._selected_track_id = track_id
        self.update()

    def set_playhead(self, frame: int) -> None:
        if self._production is not None:
            frame = max(0, min(int(frame), self._production.duration_frames))
        else:
            frame = max(0, int(frame))
        if frame != self._playhead_frame:
            self._playhead_frame = frame
            self.update()

    @property
    def playhead_frame(self) -> int:
        return self._playhead_frame

    def set_scroll_offsets(self, horizontal: int, vertical: int) -> None:
        if horizontal == self._h_offset and vertical == self._v_offset:
            return
        max_h = max(0, self.content_width() - self._viewport_size.width())
        max_v = max(0, self.content_height() - self._viewport_size.height())
        self._h_offset = max(0, min(horizontal, max_h))
        self._v_offset = max(0, min(vertical, max_v))
        self.update()

    def set_viewport_size(self, width: int, height: int) -> None:
        self._viewport_size = QSize(max(1, width), max(1, height))
        self._sync_size()

    def set_pixels_per_second(self, value: float) -> None:
        clamped = max(MIN_PX_PER_SECOND, min(MAX_PX_PER_SECOND, float(value)))
        if abs(clamped - self.pixels_per_second) < 1e-9:
            return
        self.pixels_per_second = clamped
        self._sync_size()
        self.zoomChanged.emit(clamped)
        self.update()

    def zoom_in(self) -> None:
        self.set_pixels_per_second(self.pixels_per_second * ZOOM_FACTOR)

    def zoom_out(self) -> None:
        self.set_pixels_per_second(self.pixels_per_second / ZOOM_FACTOR)

    def reset_zoom(self) -> None:
        self.set_pixels_per_second(DEFAULT_PX_PER_SECOND)

    # -------------------------------------------------------------- geometry
    def content_width(self) -> int:
        if self._production is None:
            return HEADER_WIDTH + 200
        seconds = self._production.duration_frames / CANONICAL_SAMPLE_RATE
        return int(math.ceil(HEADER_WIDTH + seconds * self.pixels_per_second)) + 2

    def content_height(self) -> int:
        count = 0 if self._production is None else len(self._production.tracks)
        return RULER_HEIGHT + count * ROW_HEIGHT + 2

    def _sync_size(self) -> None:
        width = max(self._viewport_size.width(), self.content_width())
        height = max(self._viewport_size.height(), self.content_height())
        if self.size() != QSize(width, height):
            self.resize(width, height)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return QSize(self.content_width(), self.content_height())

    def frame_to_x(self, frame: int) -> float:
        return HEADER_WIDTH + frame / CANONICAL_SAMPLE_RATE * self.pixels_per_second

    def x_to_frame_unclamped(self, x: float) -> int:
        return int(round((x - HEADER_WIDTH) / self.pixels_per_second * CANONICAL_SAMPLE_RATE))

    def x_to_frame(self, x: float) -> int:
        frame = self.x_to_frame_unclamped(x)
        if self._production is not None:
            return max(0, min(frame, self._production.duration_frames))
        return max(0, frame)

    def track_index_at(self, y: float) -> int | None:
        if self._production is None:
            return None
        if y < RULER_HEIGHT:
            return None
        index = int((y - RULER_HEIGHT) // ROW_HEIGHT)
        if 0 <= index < len(self._production.tracks):
            return index
        return None

    def header_mute_rect(self, track_index: int) -> QRectF:
        # Track headers are fixed horizontally; painted coordinates include the
        # horizontal scroll offset of the viewport.
        top = RULER_HEIGHT + track_index * ROW_HEIGHT
        dx, dy, w, h = TRACK_HEADER_MUTE
        return QRectF(self._h_offset + dx, top + dy, w, h)

    def header_solo_rect(self, track_index: int) -> QRectF:
        top = RULER_HEIGHT + track_index * ROW_HEIGHT
        dx, dy, w, h = TRACK_HEADER_SOLO
        return QRectF(self._h_offset + dx, top + dy, w, h)

    def clip_rect(self, track_index: int, clip: Clip) -> QRectF:
        top = RULER_HEIGHT + track_index * ROW_HEIGHT
        left = self.frame_to_x(clip.timeline_start_frame)
        right = self.frame_to_x(clip.timeline_end_frame)
        return QRectF(left, top + CLIP_INSET_Y, max(2.0, right - left), ROW_HEIGHT - 2 * CLIP_INSET_Y)

    def clip_at(self, canvas_point: QPointF) -> tuple[int, Track, Clip, str] | None:
        if self._production is None:
            return None
        index = self.track_index_at(canvas_point.y())
        if index is None:
            return None
        track = self._production.tracks[index]
        for clip in reversed(track.clips):
            rect = self.clip_rect(index, clip)
            if rect.contains(canvas_point):
                return index, track, clip, ("left" if canvas_point.x() - rect.left() <= CLIP_EDGE_PIXELS else ("right" if rect.right() - canvas_point.x() <= CLIP_EDGE_PIXELS else "body"))
        return None

    # ------------------------------------------------------------------ snapping
    def snap_frame(
        self,
        frame: int,
        *,
        exclude_clip_ids: tuple[str, ...] = (),
        disable: bool = False,
    ) -> int:
        """Snap a frame to the 0.1 s grid, other clip edges or the playhead."""
        frame = max(0, int(frame))
        if disable or self._production is None:
            return frame
        grid_candidate = _snap_to_grid(frame)
        candidates = [grid_candidate]
        threshold = int(round(SNAP_THRESHOLD_PIXELS / self.pixels_per_second * CANONICAL_SAMPLE_RATE))
        for _, clip in self._production.iter_clips():
            if clip.clip_id in exclude_clip_ids:
                continue
            for edge in (clip.timeline_start_frame, clip.timeline_end_frame):
                if abs(edge - frame) <= threshold:
                    candidates.append(edge)
        if abs(self._playhead_frame - frame) <= threshold:
            candidates.append(self._playhead_frame)
        best = min(candidates, key=lambda value: (abs(value - frame), value))
        return max(0, best)

    # ------------------------------------------------------------------ painting
    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        hs, vs = self._h_offset, self._v_offset
        view_w = self._viewport_size.width()
        view_h = self._viewport_size.height()
        view = QRectF(hs, vs, view_w, view_h)
        painter.fillRect(view, QColor(COLORS["bg"]))

        production = self._production
        tracks = () if production is None else production.tracks
        total_clips = 0 if production is None else sum(len(track.clips) for track in tracks)
        painted_tracks = 0
        painted_clips = 0

        # --- lanes + clips (clipped to the region right of header, below ruler)
        content_region = QRectF(
            hs + HEADER_WIDTH, vs + RULER_HEIGHT, max(0.0, view_w - HEADER_WIDTH), max(0.0, view_h - RULER_HEIGHT)
        )
        painter.save()
        painter.setClipRect(content_region)
        if production is not None:
            duration_x = self.frame_to_x(production.duration_frames)
            # Dim area beyond project duration.
            if duration_x < content_region.right():
                painter.fillRect(
                    QRectF(duration_x, content_region.top(), content_region.right() - duration_x, content_region.height()),
                    QColor("#101216"),
                )
            for index, track in enumerate(tracks):
                lane_top = RULER_HEIGHT + index * ROW_HEIGHT
                lane_rect = QRectF(hs + HEADER_WIDTH, lane_top, max(0.0, view_w - HEADER_WIDTH), ROW_HEIGHT)
                if lane_rect.bottom() < vs + RULER_HEIGHT or lane_rect.top() > vs + view_h:
                    continue
                painted_tracks += 1
                if track.track_id == self._selected_track_id:
                    painter.fillRect(lane_rect, QColor(COLORS["surface"]))
                elif index % 2 == 1:
                    painter.fillRect(lane_rect, QColor("#1b1f26"))
                painter.setPen(QPen(QColor(COLORS["border"]), 1))
                painter.drawLine(QPointF(lane_rect.left(), lane_rect.bottom()), QPointF(lane_rect.right(), lane_rect.bottom()))
                role_color = QColor(ROLE_COLORS.get(track.role, COLORS["accent"]))
                for clip in track.clips:
                    rect = self.clip_rect(index, clip)
                    rect.translate(hs, 0)
                    if rect.right() < content_region.left() or rect.left() > content_region.right():
                        continue
                    painted_clips += 1
                    self._paint_clip(painter, index, track, clip, rect, role_color)
        painter.restore()

        # --- track headers (fixed to the left while scrolling horizontally)
        header_region = QRectF(hs, vs + RULER_HEIGHT, HEADER_WIDTH, max(0.0, view_h - RULER_HEIGHT))
        painter.save()
        painter.setClipRect(header_region)
        self._mute_rects.clear()
        self._solo_rects.clear()
        if production is not None:
            for index, track in enumerate(tracks):
                lane_top = RULER_HEIGHT + index * ROW_HEIGHT
                header_rect = QRectF(hs, lane_top, HEADER_WIDTH, ROW_HEIGHT)
                if header_rect.bottom() < vs + RULER_HEIGHT or header_rect.top() > vs + view_h:
                    continue
                selected = track.track_id == self._selected_track_id
                painter.fillRect(header_rect, QColor(COLORS["surface_high"] if selected else COLORS["surface"]))
                role_color = QColor(ROLE_COLORS.get(track.role, COLORS["accent"]))
                painter.fillRect(QRectF(hs, lane_top, 5, ROW_HEIGHT), role_color)
                if selected:
                    painter.fillRect(QRectF(hs + 5, lane_top, 2, ROW_HEIGHT), QColor(COLORS["accent"]))
                painter.setPen(QPen(QColor(COLORS["border"]), 1))
                painter.drawLine(QPointF(hs, lane_top + ROW_HEIGHT), QPointF(hs + HEADER_WIDTH, lane_top + ROW_HEIGHT))
                painter.drawLine(QPointF(hs + HEADER_WIDTH, lane_top), QPointF(hs + HEADER_WIDTH, lane_top + ROW_HEIGHT))
                name_font = QFont(painter.font())
                name_font.setPointSizeF(9.5)
                name_font.setBold(selected)
                painter.setFont(name_font)
                painter.setPen(QColor(COLORS["text"]))
                painter.drawText(
                    QRectF(hs + 13, lane_top + 5, HEADER_WIDTH - 20, 18),
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    track.name,
                )
                meta_font = QFont(painter.font())
                meta_font.setPointSizeF(7.5)
                meta_font.setBold(False)
                painter.setFont(meta_font)
                painter.setPen(QColor(COLORS["muted"]))
                meta = f"{_ROLE_LABELS.get(track.role, track.role)} · {track.gain_db:+.1f} dB · pan {track.pan:+.2f}"
                painter.drawText(
                    QRectF(hs + 13, lane_top + 24, HEADER_WIDTH - 16, 16),
                    int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                    meta,
                )
                for label, rect_offset, active, color_on in (
                    ("M", TRACK_HEADER_MUTE, track.mute, COLORS["danger"]),
                    ("S", TRACK_HEADER_SOLO, track.solo, COLORS["accent"]),
                ):
                    rect = QRectF(hs + rect_offset[0], lane_top + rect_offset[1], rect_offset[2], rect_offset[3])
                    if label == "M":
                        self._mute_rects[index] = rect
                    else:
                        self._solo_rects[index] = rect
                    painter.setPen(QPen(QColor(color_on if active else COLORS["border"]), 1))
                    painter.setBrush(QColor(color_on if active else COLORS["bg"]))
                    painter.drawRoundedRect(rect, 3, 3)
                    painter.setPen(QColor("#16191e" if active else COLORS["muted"]))
                    painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), label)
                if track.mute:
                    painter.setPen(QPen(QColor(COLORS["danger"]), 1))
                    painter.drawLine(QPointF(hs + 12, lane_top + 14), QPointF(hs + 20, lane_top + 14))
        else:
            painter.setPen(QColor(COLORS["muted"]))
            painter.drawText(
                QRectF(hs + 12, vs + RULER_HEIGHT + 16, HEADER_WIDTH - 20, 40),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                "No project open.\nFile → New Project.",
            )
        painter.restore()

        # --- ruler (fixed to the top while scrolling vertically)
        ruler_region = QRectF(hs, vs, view_w, RULER_HEIGHT)
        painter.save()
        painter.setClipRect(ruler_region)
        painter.fillRect(ruler_region, QColor(COLORS["surface_alt"]))
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        painter.drawLine(QPointF(hs, vs + RULER_HEIGHT), QPointF(hs + view_w, vs + RULER_HEIGHT))
        if production is not None:
            step = next(
                (value for value in _RULER_STEPS_SECONDS if value * self.pixels_per_second >= 72.0),
                _RULER_STEPS_SECONDS[-1],
            )
            minor = step / 5.0
            duration_seconds = production.duration_frames / CANONICAL_SAMPLE_RATE
            tick_font = QFont(painter.font())
            tick_font.setPointSizeF(7.5)
            painter.setFont(tick_font)
            first_index = max(0, int(math.floor((content_region.left() - HEADER_WIDTH - self.pixels_per_second * step) / (step * self.pixels_per_second))))
            second = first_index * step
            limit = min(duration_seconds, (content_region.right() - HEADER_WIDTH) / self.pixels_per_second) + step
            while second <= limit + 1e-9:
                frame = int(round(second * CANONICAL_SAMPLE_RATE))
                x = self.frame_to_x(frame)
                if hs + HEADER_WIDTH - 1 <= x <= hs + view_w + 1 and second <= duration_seconds + 1e-9:
                    painter.setPen(QPen(QColor(COLORS["muted"]), 1))
                    painter.drawLine(QPointF(x, vs + RULER_HEIGHT - 11), QPointF(x, vs + RULER_HEIGHT))
                    if step >= 1.0 and abs(step - round(step)) < 1e-9:
                        total = int(round(second))
                        label = f"{total // 60:02d}:{total % 60:02d}"
                    else:
                        label = f"{second:.2f}".rstrip("0").rstrip(".") + "s"
                    painter.setPen(QColor(COLORS["text"]))
                    painter.drawText(QRectF(x + 3, vs + 2, 70, 14), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), label)
                for minor_index in range(1, 5):
                    m_second = second + minor * minor_index
                    if m_second > duration_seconds + 1e-9:
                        break
                    mx = self.frame_to_x(int(round(m_second * CANONICAL_SAMPLE_RATE)))
                    if hs + HEADER_WIDTH - 1 <= mx <= hs + view_w + 1:
                        painter.setPen(QPen(QColor(COLORS["border"]), 1))
                        painter.drawLine(QPointF(mx, vs + RULER_HEIGHT - 6), QPointF(mx, vs + RULER_HEIGHT))
                second += step
        painter.restore()

        # --- top-left corner
        painter.save()
        painter.setClipRect(QRectF(hs, vs, HEADER_WIDTH, RULER_HEIGHT))
        painter.fillRect(QRectF(hs, vs, HEADER_WIDTH, RULER_HEIGHT), QColor(COLORS["surface_alt"]))
        painter.setPen(QPen(QColor(COLORS["border"]), 1))
        painter.drawLine(QPointF(hs, vs + RULER_HEIGHT), QPointF(hs + HEADER_WIDTH, vs + RULER_HEIGHT))
        painter.drawLine(QPointF(hs + HEADER_WIDTH, vs), QPointF(hs + HEADER_WIDTH, vs + RULER_HEIGHT))
        corner_font = QFont(painter.font())
        corner_font.setPointSizeF(8.0)
        corner_font.setBold(True)
        painter.setFont(corner_font)
        painter.setPen(QColor(COLORS["muted"]))
        painter.drawText(QRectF(hs + 10, vs, HEADER_WIDTH - 16, RULER_HEIGHT), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), "TRACKS")
        painter.restore()

        # --- playhead
        if production is not None:
            px = self.frame_to_x(self._playhead_frame)
            if hs + HEADER_WIDTH <= px <= hs + view_w:
                painter.save()
                painter.setClipRect(QRectF(hs + HEADER_WIDTH, vs, max(0.0, view_w - HEADER_WIDTH), view_h))
                painter.setPen(QPen(QColor(COLORS["accent"]), 1.5))
                painter.drawLine(QPointF(px, vs), QPointF(px, vs + view_h))
                painter.setBrush(QColor(COLORS["accent"]))
                painter.setPen(Qt.PenStyle.NoPen)
                marker = QPainterPath()
                marker.moveTo(px - 5, vs)
                marker.lineTo(px + 5, vs)
                marker.lineTo(px, vs + 8)
                marker.closeSubpath()
                painter.drawPath(marker)
                painter.restore()

        # --- drag-drop target highlight
        if self._drop_target is not None and production is not None:
            index, frame = self._drop_target
            if 0 <= index < len(tracks):
                lane_rect = QRectF(hs + HEADER_WIDTH, RULER_HEIGHT + index * ROW_HEIGHT, max(0.0, view_w - HEADER_WIDTH), ROW_HEIGHT)
                x = self.frame_to_x(frame)
                painter.save()
                painter.setClipRect(QRectF(hs + HEADER_WIDTH, vs + RULER_HEIGHT, max(0.0, view_w - HEADER_WIDTH), max(0.0, view_h - RULER_HEIGHT)))
                painter.setPen(QPen(QColor(COLORS["accent"]), 1.5, Qt.PenStyle.DashLine))
                painter.setBrush(QColor(232, 163, 61, 30))
                painter.drawRect(lane_rect)
                painter.drawLine(QPointF(x, vs + RULER_HEIGHT), QPointF(x, vs + view_h))
                painter.restore()

        if production is None:
            painter.setPen(QColor(COLORS["muted"]))
            painter.drawText(content_region, int(Qt.AlignmentFlag.AlignCenter), "Create or open a production to start editing.")

        painter.end()
        self.last_paint_stats = {
            "total_tracks": len(tracks),
            "painted_tracks": painted_tracks,
            "total_clips": total_clips,
            "painted_clips": painted_clips,
        }

    def _paint_clip(
        self,
        painter: QPainter,
        index: int,
        track: Track,
        clip: Clip,
        rect: QRectF,
        role_color: QColor,
    ) -> None:
        selected = clip.clip_id == self._selected_clip_id
        unresolved = self._clip_status.get(clip.clip_id) == "unresolved"
        fill = QColor(role_color)
        fill.setAlpha(120 if selected else 80)
        border = QColor(COLORS["danger"] if unresolved else (COLORS["text"] if selected else role_color))
        painter.setBrush(fill)
        if unresolved:
            painter.setPen(QPen(border, 2.0, Qt.PenStyle.DashLine))
        else:
            painter.setPen(QPen(border, 2.0 if selected else 1.0))
        painter.drawRoundedRect(rect, 4, 4)

        inner = QRectF(rect.left() + 6, rect.top() + 2, max(0.0, rect.width() - 12), 17)
        if inner.width() > 18:
            painter.save()
            painter.setClipRect(QRectF(rect.adjusted(2, 2, -2, -2)))
            title_font = QFont(painter.font())
            title_font.setPointSizeF(8.0)
            title_font.setBold(True)
            painter.setFont(title_font)
            painter.setPen(QColor(COLORS["text"]))
            label = self._clip_labels.get(clip.clip_id, clip.asset_id)
            prefix = "! " if unresolved else ""
            painter.drawText(
                inner,
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                f"{prefix}{label} · {clip.clip_frames / CANONICAL_SAMPLE_RATE:.2f}s",
            )
            detail_font = QFont(painter.font())
            detail_font.setPointSizeF(7.0)
            detail_font.setBold(False)
            painter.setFont(detail_font)
            painter.setPen(QColor(COLORS["muted"] if not unresolved else "#ffd6d2"))
            detail = "Unresolved — fix before preview/export" if unresolved else (
                f"{clip.gain_db:+.1f} dB · pan {clip.pan:+.2f}"
                + (f" · fade {clip.fade_in_frames / CANONICAL_SAMPLE_RATE:.2f}/{clip.fade_out_frames / CANONICAL_SAMPLE_RATE:.2f}s" if (clip.fade_in_frames or clip.fade_out_frames) else "")
            )
            painter.drawText(
                QRectF(rect.left() + 6, rect.top() + 19, max(0.0, rect.width() - 12), rect.height() - 21),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                detail,
            )
            painter.restore()

        # Linear fade hints (visual lines only; audio fades are M2B).
        length = clip.clip_frames
        if length > 0:
            if clip.fade_in_frames > 0:
                ratio = min(1.0, clip.fade_in_frames / length)
                fade_w = max(3.0, (rect.width() - 4) * ratio)
                painter.setPen(QPen(QColor(COLORS["text"]), 1.0))
                painter.drawLine(QPointF(rect.left() + 1, rect.bottom() - 1), QPointF(rect.left() + 1 + fade_w, rect.top() + 1))
            if clip.fade_out_frames > 0:
                ratio = min(1.0, clip.fade_out_frames / length)
                fade_w = max(3.0, (rect.width() - 4) * ratio)
                painter.setPen(QPen(QColor(COLORS["text"]), 1.0))
                painter.drawLine(QPointF(rect.right() - 1 - fade_w, rect.top() + 1), QPointF(rect.right() - 1, rect.bottom() - 1))

    # ------------------------------------------------------------------ mouse
    def _canvas_point(self, event: QMouseEvent) -> QPointF:
        # Qt delivers child-widget coordinates that already include the scroll
        # offsets, so no extra offset is added here.
        return QPointF(event.position())

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        production = self._production
        if production is None:
            return
        point = self._canvas_point(event)
        alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        view_top, view_left = self._v_offset, self._h_offset

        # Ruler: click-seek.
        if point.y() < view_top + RULER_HEIGHT and point.x() >= view_left + HEADER_WIDTH:
            frame = self.x_to_frame(point.x())
            if not alt:
                frame = self.snap_frame(frame)
            frame = max(0, min(frame, production.duration_frames))
            self._playhead_frame = frame
            self.update()
            self.playheadChanged.emit(frame)
            return

        # Track header: mute/solo/select.
        if view_left <= point.x() < view_left + HEADER_WIDTH and point.y() >= view_top + RULER_HEIGHT:
            index = self.track_index_at(point.y())
            if index is None:
                self.selectionChanged.emit(None, None)
                return
            track = production.tracks[index]
            for rects, signal, flag in (
                (self._mute_rects, self.trackMuteToggled, track.mute),
                (self._solo_rects, self.trackSoloToggled, track.solo),
            ):
                rect = rects.get(index)
                if rect is not None and rect.contains(point):
                    signal.emit(track.track_id, not flag)
                    return
            # Deterministic fallback when the header has not been painted yet.
            local_x = point.x() - view_left
            local_y = point.y() - (RULER_HEIGHT + index * ROW_HEIGHT)
            mx, my, mw, mh = TRACK_HEADER_MUTE
            sx, sy, sw, sh = TRACK_HEADER_SOLO
            if mx <= local_x <= mx + mw and my <= local_y <= my + mh:
                self.trackMuteToggled.emit(track.track_id, not track.mute)
                return
            if sx <= local_x <= sx + sw and sy <= local_y <= sy + sh:
                self.trackSoloToggled.emit(track.track_id, not track.solo)
                return
            self.selectionChanged.emit(None, track.track_id)
            return

        if point.y() < view_top + RULER_HEIGHT:
            return

        hit = self.clip_at(point)
        if hit is not None:
            index, track, clip, zone = hit
            self.selectionChanged.emit(clip.clip_id, track.track_id)
            mode = "move" if zone == "body" else ("trim_left" if zone == "left" else "trim_right")
            self._drag = _DragState(
                mode=mode,
                clip_id=clip.clip_id,
                track_id=track.track_id,
                press_canvas_x=point.x(),
                press_canvas_y=point.y(),
                original_start=clip.timeline_start_frame,
                original_source_in=clip.source_in_frame,
                original_source_out=clip.source_out_frame,
                original_fade_in=clip.fade_in_frames,
                original_fade_out=clip.fade_out_frames,
            )
            return

        index = self.track_index_at(point.y())
        if index is None:
            self.selectionChanged.emit(None, None)
            return
        track = production.tracks[index]
        self.selectionChanged.emit(None, track.track_id)
        frame = self.x_to_frame(point.x())
        if not alt:
            frame = self.snap_frame(frame)
        frame = max(0, min(frame, production.duration_frames))
        self._playhead_frame = frame
        self.update()
        self.playheadChanged.emit(frame)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        drag = self._drag
        if drag is None:
            super().mouseMoveEvent(event)
            return
        point = self._canvas_point(event)
        if not drag.active:
            if (
                abs(point.x() - drag.press_canvas_x) < DRAG_THRESHOLD_PIXELS
                and abs(point.y() - drag.press_canvas_y) < DRAG_THRESHOLD_PIXELS
            ):
                return
            drag.active = True
        alt = bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        delta_frames = int(
            round((point.x() - drag.press_canvas_x) / self.pixels_per_second * CANONICAL_SAMPLE_RATE)
        )
        if drag.mode == "move":
            raw_start = max(0, drag.original_start + delta_frames)
            new_start = self.snap_frame(raw_start, exclude_clip_ids=(drag.clip_id,), disable=alt)
            payload: tuple = (new_start,)
            if payload != drag.last_payload:
                drag.last_payload = payload
                self.clipMovePreview.emit(drag.clip_id, new_start)
        elif drag.mode == "trim_left":
            raw_start = drag.original_start + delta_frames
            max_delta = drag.original_source_out - drag.original_source_in - 1
            raw_start = max(drag.original_start - drag.original_source_in, min(raw_start, drag.original_start + max_delta))
            snapped = self.snap_frame(raw_start, exclude_clip_ids=(drag.clip_id,), disable=alt)
            snapped = max(drag.original_start - drag.original_source_in, min(snapped, drag.original_start + max_delta))
            shift = snapped - drag.original_start
            new_source_in = drag.original_source_in + shift
            new_source_out = drag.original_source_out
            new_fade_in = drag.original_fade_in
            new_length = new_source_out - new_source_in
            fade_total = new_fade_in + drag.original_fade_out
            if fade_total > new_length:
                new_fade_in = max(0, new_length - drag.original_fade_out)
            payload = (snapped, new_source_in, new_source_out, new_fade_in, drag.original_fade_out)
            if payload != drag.last_payload:
                drag.last_payload = payload
                self.clipTrimPreview.emit(drag.clip_id, *payload)
        else:  # trim_right
            original_length = drag.original_source_out - drag.original_source_in
            original_end = timeline_end_frame(
                drag.original_start, drag.original_source_in, drag.original_source_out
            )
            raw_end = original_end + delta_frames
            minimum_length = min(original_length, drag.original_fade_in + drag.original_fade_out)
            minimum_length = max(1, minimum_length)
            # Never trim past the verified canonical asset length when known.
            # A clip that is already beyond it (unresolved) may only shrink.
            canonical = self._clip_canonical_frames.get(drag.clip_id)
            max_length = original_length
            if canonical is not None:
                max_length = max(original_length, canonical - drag.original_source_in)
            minimum_end = drag.original_start + minimum_length
            maximum_end = drag.original_start + max_length
            raw_end = max(minimum_end, min(raw_end, maximum_end))
            snapped_end = self.snap_frame(raw_end, exclude_clip_ids=(drag.clip_id,), disable=alt)
            snapped_end = max(minimum_end, min(snapped_end, maximum_end))
            new_length = snapped_end - drag.original_start
            new_source_out = drag.original_source_in + new_length
            new_fade_out = drag.original_fade_out
            if drag.original_fade_in + new_fade_out > new_length:
                new_fade_out = max(0, new_length - drag.original_fade_in)
            payload = (drag.original_start, drag.original_source_in, new_source_out, drag.original_fade_in, new_fade_out)
            if payload != drag.last_payload:
                drag.last_payload = payload
                self.clipTrimPreview.emit(drag.clip_id, *payload)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        drag = self._drag
        if drag is None or event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        self._drag = None
        if drag.active:
            self.clipGestureFinished.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt API
        if event.key() == Qt.Key.Key_Escape and self._drag is not None:
            drag = self._drag
            self._drag = None
            if drag.active:
                self.clipGestureCancelled.emit()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt API
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_in()
            elif delta < 0:
                self.zoom_out()
            event.accept()
            return
        event.ignore()

    # ------------------------------------------------------------- drag & drop
    @staticmethod
    def _parse_asset_mime(event) -> dict[str, Any] | None:
        mime = event.mimeData()
        if mime is None or not mime.hasFormat(ASSET_MIME_TYPE):
            return None
        try:
            raw = bytes(mime.data(ASSET_MIME_TYPE)).decode("utf-8")
            payload = json.loads(raw)
        except (UnicodeDecodeError, ValueError, TypeError):
            return None
        if not isinstance(payload, dict):
            return None
        for key in ("asset_id", "asset_sha256", "asset_type"):
            if not isinstance(payload.get(key), str) or not payload[key]:
                return None
        return payload

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt API
        if self._parse_asset_mime(event) is not None and self._production is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:  # noqa: N802 - Qt API
        if self._parse_asset_mime(event) is None or self._production is None:
            event.ignore()
            return
        # Drag/drop events are addressed in canvas coordinates (they already
        # include the viewport scroll offsets, like mouse events).
        point = QPointF(event.position())
        index = self.track_index_at(point.y())
        if index is None or point.x() < self._h_offset + HEADER_WIDTH:
            self._drop_target = None
            event.ignore()
            self.update()
            return
        frame = self.x_to_frame(point.x())
        if not (event.modifiers() & Qt.KeyboardModifier.AltModifier):
            frame = self.snap_frame(frame)
        self._drop_target = (index, frame)
        event.acceptProposedAction()
        self.update()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802 - Qt API
        self._drop_target = None
        self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt API
        payload = self._parse_asset_mime(event)
        self._drop_target = None
        if payload is None or self._production is None:
            event.ignore()
            return
        point = QPointF(event.position())
        index = self.track_index_at(point.y())
        if index is None or point.x() < self._h_offset + HEADER_WIDTH:
            event.ignore()
            self.update()
            return
        frame = self.x_to_frame(point.x())
        if not (event.modifiers() & Qt.KeyboardModifier.AltModifier):
            frame = self.snap_frame(frame)
        self.assetDropped.emit(payload, int(frame), int(index))
        event.acceptProposedAction()
        self.update()


class TimelineView(QWidget):
    """Toolbar + horizontal/vertical scrolling area hosting the canvas."""

    addTrackRequested = Signal(str)
    assetAddRequested = Signal()  # placeholder signal kept for symmetry (unused)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.add_track_button = QToolButton()
        self.add_track_button.setText("Add Track")
        self.add_track_button.setIcon(make_icon("add", COLORS["accent"]))
        self.add_track_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_track_menu = QMenu(self.add_track_button)
        for role in ASSET_TYPES:
            action = self.add_track_menu.addAction(f"{_ROLE_LABELS.get(role, role)} ({role})")
            action.setData(role)
            action.triggered.connect(lambda _checked=False, r=role: self.addTrackRequested.emit(r))
        self.add_track_button.setMenu(self.add_track_menu)
        toolbar.addWidget(self.add_track_button)

        self.clip_hint = QLabel("Timeline (frames @ 44.1 kHz; ruler in seconds)")
        self.clip_hint.setObjectName("Muted")
        toolbar.addWidget(self.clip_hint)
        toolbar.addStretch(1)

        self.zoom_out_button = QToolButton()
        self.zoom_out_button.setText("−")
        self.zoom_out_button.setToolTip("Zoom out (Ctrl+wheel)")
        self.zoom_out_button.clicked.connect(lambda: self.canvas.zoom_out())
        toolbar.addWidget(self.zoom_out_button)

        self.zoom_label = QLabel("100%")
        self.zoom_label.setObjectName("Muted")
        self.zoom_label.setMinimumWidth(46)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        toolbar.addWidget(self.zoom_label)

        self.zoom_in_button = QToolButton()
        self.zoom_in_button.setText("+")
        self.zoom_in_button.setToolTip("Zoom in (Ctrl+wheel)")
        self.zoom_in_button.clicked.connect(lambda: self.canvas.zoom_in())
        toolbar.addWidget(self.zoom_in_button)

        self.fit_button = QToolButton()
        self.fit_button.setText("Reset Zoom")
        self.fit_button.clicked.connect(lambda: self.canvas.reset_zoom())
        toolbar.addWidget(self.fit_button)
        layout.addLayout(toolbar)

        self.scroll_area = QScrollArea()
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setWidgetResizable(False)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.canvas = TimelineCanvas()
        self.scroll_area.setWidget(self.canvas)
        self.scroll_area.viewport().installEventFilter(self)
        self.scroll_area.horizontalScrollBar().valueChanged.connect(self._scroll_changed)
        self.scroll_area.verticalScrollBar().valueChanged.connect(self._scroll_changed)
        self.canvas.zoomChanged.connect(self._update_zoom_label)
        layout.addWidget(self.scroll_area, 1)
        self._update_zoom_label(self.canvas.pixels_per_second)
        self.canvas.set_viewport_size(
            self.scroll_area.viewport().width(), self.scroll_area.viewport().height()
        )

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt API
        if watched is self.scroll_area.viewport() and event.type() == event.Type.Resize:
            self.canvas.set_viewport_size(event.size().width(), event.size().height())
            self._scroll_changed()
        return super().eventFilter(watched, event)

    def _scroll_changed(self, *_args) -> None:
        self.canvas.set_scroll_offsets(
            self.scroll_area.horizontalScrollBar().value(),
            self.scroll_area.verticalScrollBar().value(),
        )

    def _update_zoom_label(self, pixels_per_second: float) -> None:
        self.zoom_label.setText(f"{pixels_per_second / DEFAULT_PX_PER_SECOND * 100:.0f}%")

    # Convenience pass-throughs.
    def set_production(self, production: Production | None) -> None:
        self.canvas.set_production(production)

    def set_resolved(self, resolved: ResolvedProduction | None) -> None:
        self.canvas.set_resolved(resolved)

    def set_selection(self, clip_id: str | None, track_id: str | None) -> None:
        self.canvas.set_selection(clip_id, track_id)

    def set_playhead(self, frame: int) -> None:
        self.canvas.set_playhead(frame)

    def ensure_frame_visible(self, frame: int) -> None:
        """Scroll horizontally so ``frame`` is inside the viewport."""
        x = self.canvas.frame_to_x(frame)
        bar = self.scroll_area.horizontalScrollBar()
        viewport_w = self.scroll_area.viewport().width()
        left = bar.value() + HEADER_WIDTH
        right = bar.value() + viewport_w
        if x < left + 40:
            bar.setValue(max(0, int(x - HEADER_WIDTH - 40)))
        elif x > right - 40:
            bar.setValue(max(0, int(x - viewport_w + 80)))


# Backwards-friendly alias used in docs/tests.
TimelineWidget = TimelineCanvas

__all__ = [
    "ROW_HEIGHT",
    "RULER_HEIGHT",
    "HEADER_WIDTH",
    "SNAP_GRID_FRAMES",
    "DEFAULT_PX_PER_SECOND",
    "ASSET_MIME_TYPE",
    "TimelineCanvas",
    "TimelineView",
    "TimelineWidget",
]
