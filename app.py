from __future__ import annotations

import calendar
import uuid
import copy
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

import wx
import wx.adv

from time_management import *
from schedule_event import ScheduleEvent
from task_item import TaskItem
from serialization import AppStorage
from recurrence import Recurrence
from google_calendar_client import GoogleCalendarClient
from edit_dialogs import EventDialog, TaskDialog

APP_TITLE = "SuperScheduler"
DATA_FILE = Path(__file__).with_name("superscheduler_data.json")
CREDENTIALS_FILE = Path(__file__).with_name("credentials.json")
TOKEN_FILE = Path(__file__).with_name("token.json")
TASK_PANEL_LEFT = "left"
TASK_PANEL_RIGHT = "right"
TASK_PANEL_MIN_WIDTH = 260
TASK_PANEL_DEFAULT_WIDTH = 300
VIEW_WEEK = "week"
VIEW_MONTH = "month"

# Modes
MODE_NA = ""
MODE_RESIZE_EVENT_START = "resize-start"
MODE_RESIZE_EVENT_END = "resize-end"
MODE_MOVE_OR_SELECT = "move-select"

# Colours
STANDARD_GREEN_DARK = "#61a765"
STANDARD_GREEN_LIGHT = "#e9f6e8"
STANDARD_BLUE_DARK = "#5797d7"
STANDARD_BLUE_LIGHT = "#d9ecff"
STANDARD_PURPLE_DARK = "#7b57d7"
STANDARD_PURPLE_LIGHT = "#e4d9ff"
STANDARD_YELLOW_DARK = "#d7bf57"
STANDARD_YELLOW_LIGHT = "#fff8d9"
STANDARD_ORANGE_DARK = "#d79757"
STANDARD_ORANGE_LIGHT = "#ffecd9"
STANDARD_BLACK = "#424242"
BACKGROUND_COLOUR = "#f7f8fb"
DEFAULT_TEXT = "#20242d"
SECONDARY_TEXT = "#455063"
STANDARD_EVENT_FILL = STANDARD_GREEN_LIGHT
STANDARD_EVENT_BORDER = STANDARD_GREEN_DARK
TASK_EVENT_FILL = STANDARD_BLUE_LIGHT
TASK_EVENT_BORDER = STANDARD_BLUE_DARK
GOOGLE_LINKED_EVENT_FILL = STANDARD_YELLOW_LIGHT
GOOGLE_LINKED_EVENT_BORDER = STANDARD_YELLOW_DARK
#PRIORITY_EVENT_FILL = STANDARD_EVENT_FILL
#PRIORITY_EVENT_BORDER = STANDARD_PURPLE_DARK

class ScheduleCanvas(wx.Panel):
    def __init__(
        self,
        parent: wx.Window,
        on_new_event: Callable[[date, int, int, str], None | ScheduleEvent],
        on_edit_event: Callable[[ScheduleEvent], None],
        on_event_changed: Callable[[ScheduleEvent, datetime, datetime], bool],
        on_delete_event: Callable[[ScheduleEvent], None],
        on_copy_event: Callable[[ScheduleEvent], None],
        on_paste_event: Callable[[datetime], None],
    ):
        super().__init__(parent, style=wx.BORDER_NONE)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        # Event State
        self.week_start = start_of_week()
        self.events: list[ScheduleEvent] = []
        self.selected_event: ScheduleEvent | None = None
        # Task Previews
        self.preview_task: TaskItem | None = None
        self.preview_day_index: int = 0
        self.preview_start_minutes: int = 0
        self.preview_duration_minutes: int = 60
        # Current time indicator
        self.current_time_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self.on_timer, self.current_time_timer)
        self.current_time_timer.Start(60000)
        # Drag State
        self.pending_drag_event: ScheduleEvent | None = None
        self.pending_drag_mode = MODE_NA
        self.pending_drag_pos: tuple[int, int] | None = None
        self.drag_started = False
        self.drag_original_start: datetime | None = None
        self.drag_original_end: datetime | None = None
        self.drag_anchor_offset_minutes = 0
        # Callables
        self.on_new_event = on_new_event
        self.on_edit_event = on_edit_event
        self.on_copy_event = on_copy_event
        self.on_paste_event = on_paste_event
        self.on_event_changed = on_event_changed
        self.on_delete_event = on_delete_event
        # Layout Variables
        self.header_height = 58
        self.time_width = 72
        self.row_height = 58
        self.day_width = 150
        self.edge_margin = 8
        self.snap_minutes = 15
        self.min_duration_minutes = 15
        # Layout
        self.header_panel = wx.Panel(self, style=wx.BORDER_NONE)
        self.header_panel.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.grid_panel = wx.ScrolledWindow(self, style=wx.BORDER_NONE | wx.VSCROLL | wx.HSCROLL)
        self.grid_panel.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.grid_panel.SetScrollRate(10, 10)
        self.header_panel.Bind(wx.EVT_PAINT, self.on_header_paint)
        self.grid_panel.Bind(wx.EVT_PAINT, self.on_grid_paint)
        self.grid_panel.Bind(wx.EVT_SIZE, self.on_size)
        self.grid_panel.Bind(wx.EVT_SCROLLWIN, self.on_scroll)
        self.grid_panel.Bind(wx.EVT_LEFT_DCLICK, self.on_double_click)
        self.grid_panel.Bind(wx.EVT_LEFT_DOWN, self.on_left_down)
        self.grid_panel.Bind(wx.EVT_LEFT_UP, self.on_left_up)
        self.grid_panel.Bind(wx.EVT_MOTION, self.on_motion)
        self.grid_panel.Bind(wx.EVT_RIGHT_DOWN, self.on_right_down)
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(self.header_panel, 0, wx.EXPAND)
        layout.Add(self.grid_panel, 1, wx.EXPAND)
        self.SetSizer(layout)
        self.header_panel.SetMinSize(wx.Size(-1, self.header_height))


    def set_week(self, week_start: date) -> None:
        self.week_start = week_start
        self.update_virtual_size()
        self.Refresh()

    def set_events(self, events: list[ScheduleEvent]) -> None:
        self.events = events
        self.Refresh()

    def on_size(self, event: wx.SizeEvent) -> None:
        self.update_virtual_size()
        self.grid_panel.Refresh()
        self.header_panel.Refresh()
        event.Skip()

    def on_scroll(self, event: wx.ScrollWinEvent) -> None:
        self.header_panel.Refresh()
        event.Skip()

    def update_virtual_size(self) -> None:
        scrollbar_width = 0
        if self.grid_panel.HasScrollbar(wx.VERTICAL):
            scrollbar_width =  wx.SystemSettings.GetMetric(wx.SYS_VSCROLL_X)or 16

        available_width = max(self.GetClientSize().width - self.time_width - scrollbar_width, 0)
        self.day_width = max(80, available_width // 7)
        self.grid_panel.SetVirtualSize(wx.Size(self.time_width + self.day_width * 7, self.row_height * 24 + 12))

    def on_double_click(self, event: wx.MouseEvent) -> None:
        x, y = self.grid_panel.CalcUnscrolledPosition(event.GetPosition())
        selected_event = self.hit_test_event(x, y)
        if selected_event:
            self.clear_drag_state()
            self.on_edit_event(selected_event)
            return

        if x < self.time_width:
            return
        day_index = min(6, max(0, (x - self.time_width) // self.day_width))
        hour = min(23, max(0, y // self.row_height))
        self.on_new_event(self.week_start + timedelta(days=day_index), hour, 0, "New Event")

    def hit_test_event(self, x: int, y: int) -> ScheduleEvent | None:
        result = self.hit_test_event_part(x, y)
        return result[0] if result else None

    def hit_test_event_part(self, x: int, y: int) -> tuple[ScheduleEvent, str] | None:
        for rect, event in reversed(self.get_event_rects()):
            if rect.Contains(x, y):
                if y <= rect.GetTop() + self.edge_margin:
                    return event, MODE_RESIZE_EVENT_START
                if y >= rect.GetBottom() - self.edge_margin:
                    return event, MODE_RESIZE_EVENT_END
                return event, MODE_MOVE_OR_SELECT
        return None

    def on_left_down(self, event: wx.MouseEvent) -> None:
        x, y = self.grid_panel.CalcUnscrolledPosition(event.GetPosition())
        hit_result = self.hit_test_event_part(x, y)
        if hit_result:
            self.selected_event, mode = hit_result
            self.pending_drag_event = self.selected_event
            self.pending_drag_mode = mode
            self.pending_drag_pos = (x, y)
            self.drag_original_start = self.selected_event.start
            self.drag_original_end = self.selected_event.end
            self.drag_anchor_offset_minutes = max(0, self.minutes_from_datetime(self.selected_event.start, y))
            self.Refresh()
        else:
            if self.selected_event is not None:
                self.selected_event = None
                self.Refresh()
        event.Skip()

    def on_motion(self, event: wx.MouseEvent) -> None:
        x, y = self.grid_panel.CalcUnscrolledPosition(event.GetPosition())
        if self.pending_drag_event and event.LeftIsDown():
            self.maybe_start_drag(x, y)
            if self.drag_started:
                self.update_drag_preview(x, y)
                return

        if not event.LeftIsDown():
            self.update_cursor(x, y)
        event.Skip()

    def set_task_preview(self, task: TaskItem | None, screen_pos: wx.Point | None) -> None:
        if task is None or screen_pos is None:
            self.preview_task = None
            self.grid_panel.Refresh()
            return

        client_pt = self.grid_panel.ScreenToClient(screen_pos)
        if not self.grid_panel.GetClientRect().Contains(client_pt):
            self.preview_task = None
            self.grid_panel.Refresh()
            return

        x, y = self.grid_panel.CalcUnscrolledPosition(client_pt)
        if x < self.time_width:
            self.preview_task = None
            self.grid_panel.Refresh()
            return

        self.preview_task = task
        self.preview_day_index = self.day_index_from_x(x)
        self.preview_start_minutes = self.floor_to_grid(self.minutes_from_y(y))
        self.Refresh()

    def on_left_up(self, event: wx.MouseEvent) -> None:
        if self.drag_started and self.pending_drag_event and self.drag_original_start and self.drag_original_end:
            if self.grid_panel.HasCapture():
                self.grid_panel.ReleaseMouse()
            elif self.HasCapture():
                self.ReleaseMouse()
            selected_event = self.pending_drag_event
            original_start = self.drag_original_start
            original_end = self.drag_original_end
            changed = selected_event.start != original_start or selected_event.end != original_end
            if changed and not self.on_event_changed(selected_event, original_start, original_end):
                selected_event.start = original_start
                selected_event.end = original_end
            self.Refresh()
        self.clear_drag_state()
        if self.preview_task is not None:
            self.preview_task = None
            self.Refresh()
        event.Skip()

    def on_right_down(self, event: wx.MouseEvent) -> None:
        x, y = self.grid_panel.CalcUnscrolledPosition(event.GetPosition())
        selected_event = self.hit_test_event(x, y)

        if self.grid_panel.HasCapture():
            self.grid_panel.ReleaseMouse()
        elif self.HasCapture():
            self.ReleaseMouse()
        self.clear_drag_state()

        day_index = self.day_index_from_x(x)
        minute = self.minutes_from_y(y)
        hour = minutes_to_hour(minute)
        click_day = self.week_start + timedelta(days=day_index)
        time = self.datetime_from_grid(day_index, minute)
        rounded_time = round_datetime_to_quarter_hour(time)

        rclick_menu = wx.Menu()
        new_id = wx.Window.NewControlId()
        edit_id = wx.Window.NewControlId()
        paste_id = wx.Window.NewControlId()
        delete_id = wx.Window.NewControlId()
        copy_id = wx.Window.NewControlId()
        rclick_menu.Append(new_id, "New Event")
        rclick_menu.Bind(wx.EVT_MENU, lambda _event: self.on_new_event(click_day, hour, 0, "New Event"), id=new_id)
        if selected_event is None:
            rclick_menu.Append(paste_id, "Paste Event")
        else:
            rclick_menu.AppendSeparator()
            rclick_menu.Append(edit_id, "Edit Event")
            rclick_menu.Append(copy_id, "Copy Event")
            rclick_menu.Append(paste_id, "Paste Event")
            rclick_menu.Append(delete_id, "Delete Event")
            rclick_menu.Bind(wx.EVT_MENU, lambda _event: self.on_edit_event(selected_event), id=edit_id)
            rclick_menu.Bind(wx.EVT_MENU, lambda _event: self.on_delete_event(selected_event), id=delete_id)
            rclick_menu.Bind(wx.EVT_MENU, lambda _event: self.on_copy_event(selected_event), id=copy_id)
        rclick_menu.Bind(wx.EVT_MENU, lambda _event: self.on_paste_event(rounded_time), id=paste_id)
        self.PopupMenu(rclick_menu)
        rclick_menu.Destroy()

    def maybe_start_drag(self, x: int, y: int) -> None:
        if self.drag_started or not self.pending_drag_pos:
            return
        start_x, start_y = self.pending_drag_pos
        if abs(x - start_x) < 4 and abs(y - start_y) < 4:
            return
        self.drag_started = True
        if not self.grid_panel.HasCapture():
            self.grid_panel.CaptureMouse()

    def update_drag_preview(self, x: int, y: int) -> None:
        if not self.pending_drag_event or not self.drag_original_start or not self.drag_original_end:
            return

        selected_event = self.pending_drag_event
        if self.pending_drag_mode == MODE_MOVE_OR_SELECT:
            duration = self.drag_original_end - self.drag_original_start
            day_index = self.day_index_from_x(x)
            start_minutes = self.minutes_from_y(y) - self.drag_anchor_offset_minutes
            start_minutes = self.snap_to_grid(start_minutes)
            max_start_minutes = (24 * 60) - max(self.min_duration_minutes, int(duration.total_seconds() // 60))
            start_minutes = min(max(0, start_minutes), max(0, max_start_minutes))
            selected_event.start = self.datetime_from_grid(day_index, start_minutes)
            selected_event.end = selected_event.start + duration
        elif self.pending_drag_mode == MODE_RESIZE_EVENT_START:
            day_index = (self.drag_original_start.date() - self.week_start).days
            start_minutes = self.snap_to_grid(self.minutes_from_y(y))
            new_start = self.datetime_from_grid(day_index, max(0, start_minutes))
            latest_start = selected_event.end - timedelta(minutes=self.min_duration_minutes)
            selected_event.start = min(new_start, latest_start)
        elif self.pending_drag_mode == MODE_RESIZE_EVENT_END:
            day_index = (self.drag_original_start.date() - self.week_start).days
            end_minutes = self.snap_to_grid(self.minutes_from_y(y))
            new_end = self.datetime_from_grid(day_index, min(24 * 60, end_minutes))
            earliest_end = selected_event.start + timedelta(minutes=self.min_duration_minutes)
            selected_event.end = max(new_end, earliest_end)

        self.Refresh()

    def update_cursor(self, x: int, y: int) -> None:
        hit_result = self.hit_test_event_part(x, y)
        if not hit_result:
            self.SetCursor(wx.Cursor(wx.CURSOR_ARROW))
            return
        _selected_event, mode = hit_result
        if mode.startswith("resize"):
            self.SetCursor(wx.Cursor(wx.CURSOR_SIZENS))
        else:
            self.SetCursor(wx.Cursor(wx.CURSOR_HAND))

    def clear_drag_state(self) -> None:
        self.pending_drag_event = None
        self.pending_drag_mode = MODE_NA
        self.pending_drag_pos = None
        self.drag_started = False
        self.drag_original_start = None
        self.drag_original_end = None
        self.drag_anchor_offset_minutes = 0

    def day_index_from_x(self, x: int) -> int:
        return min(6, max(0, (x - self.time_width) // self.day_width))

    def minutes_from_y(self, y: int) -> int:
        raw_minutes = int((y) / self.row_height * 60)
        return min(24 * 60, max(0, raw_minutes))

    def snap_to_grid(self, minutes: int) -> int:
        return int(round(minutes / self.snap_minutes) * self.snap_minutes)

    def floor_to_grid(self, minutes: int) -> int:
        return minutes - (minutes % self.snap_minutes)

    def datetime_from_grid(self, day_index: int, minutes: int) -> datetime:
        event_day = self.week_start + timedelta(days=day_index)
        return datetime.combine(event_day, datetime.min.time()).replace(tzinfo=local_tz()) + timedelta(minutes=minutes)

    def minutes_since_midnight(self, value: datetime) -> int:
        return value.hour * 60 + value.minute

    def minutes_from_datetime(self, start_value: datetime, y: int) -> int:
        clicked_minutes = self.minutes_from_y(y)
        return self.snap_to_grid(clicked_minutes - self.minutes_since_midnight(start_value))

    def get_event_rects(self) -> list[tuple[wx.Rect, ScheduleEvent]]:
        event_rects = []
        week_end = self.week_start + timedelta(days=7)

        for event in sorted(self.events, key=lambda item: item.start):
            if event.end.date() < self.week_start or event.start.date() >= week_end:
                continue

            day_index = (event.start.date() - self.week_start).days
            if day_index < 0 or day_index > 6:
                continue

            minutes_from_midnight = event.start.hour * 60 + event.start.minute
            duration_minutes = max(30, int((event.end - event.start).total_seconds() // 60))
            x = self.time_width + day_index * self.day_width + 6
            y = int(minutes_from_midnight / 60 * self.row_height) + 3
            width = self.day_width - 12
            height = max(28, int(duration_minutes / 60 * self.row_height) - 6)
            event_rects.append((wx.Rect(x, y, width, height), event))

        return event_rects

    def paste_event(self):
        client_pos = self.grid_panel.ScreenToClient(wx.GetMousePosition())
        if not self.grid_panel.GetClientRect().Contains(client_pos):
            return
        x, y = self.grid_panel.CalcUnscrolledPosition(client_pos)
        day_index = self.day_index_from_x(x)
        minute = self.minutes_from_y(y)
        start_time = self.datetime_from_grid(day_index, minute)
        self.on_paste_event(start_time)

    def on_header_paint(self, _event: wx.PaintEvent) -> None:
        dc = wx.AutoBufferedPaintDC(self.header_panel)
        dc.SetBackground(wx.Brush(wx.Colour(BACKGROUND_COLOUR)))
        dc.Clear()

        scroll_x = self.grid_panel.GetScrollPos(wx.HORIZONTAL)
        scroll_pixels = self.grid_panel.GetScrollPixelsPerUnit()
        pixels_per_unit = scroll_pixels[0] if isinstance(scroll_pixels, tuple) else scroll_pixels.GetWidth()
        dc.SetDeviceOrigin(-scroll_x * pixels_per_unit, 0)
        self.draw_headers(dc)

    def on_grid_paint(self, _event: wx.PaintEvent) -> None:
        dc = wx.AutoBufferedPaintDC(self.grid_panel)
        self.grid_panel.PrepareDC(dc)
        dc.SetBackground(wx.Brush(wx.Colour(BACKGROUND_COLOUR)))
        dc.Clear()

        self.draw_grid(dc)
        self.draw_events(dc)
        self.draw_task_preview(dc)
        self.draw_current_time_line(dc)

    def draw_headers(self, dc: wx.DC) -> None:
        dc.SetPen(wx.Pen(wx.Colour("#d7dbe3"), 1))
        dc.SetBrush(wx.Brush(wx.Colour("#ffffff")))
        dc.DrawRectangle(0, 0, self.time_width + self.day_width * 7, self.header_height)

        label_font = wx.Font(10, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        small_font = wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        for day_index in range(7):
            current_day = self.week_start + timedelta(days=day_index)
            x = self.time_width + day_index * self.day_width
            dc.DrawLine(x, 0, x, self.header_height + self.row_height * 24)
            dc.SetFont(label_font)
            dc.SetTextForeground(wx.Colour(DEFAULT_TEXT))
            dc.DrawText(current_day.strftime("%a"), x + 10, 10)
            dc.SetFont(small_font)
            dc.SetTextForeground(wx.Colour("#5f6776"))
            dc.DrawText(current_day.strftime("%b %d"), x + 10, 31)

    def draw_grid(self, dc: wx.DC) -> None:
        time_font = wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        dc.SetFont(time_font)
        dc.SetTextForeground(wx.Colour("#717887"))

        for hour in range(25):
            y = hour * self.row_height
            dc.SetPen(wx.Pen(wx.Colour("#e2e5eb"), 1))
            dc.DrawLine(self.time_width, y, self.time_width + self.day_width * 7, y)
            if hour < 24:
                dc.DrawText(f"{hour:02d}:00", 16, y + 6)

        dc.SetPen(wx.Pen(wx.Colour("#d7dbe3"), 1))
        dc.DrawLine(self.time_width, 0, self.time_width, self.row_height * 24)
        for day_index in range(8):
            x = self.time_width + day_index * self.day_width
            dc.DrawLine(x, 0, x, self.row_height * 24)

    def draw_events(self, dc: wx.DC) -> None:
        title_font = wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        meta_font = wx.Font(7, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        for rect, event in self.get_event_rects():
            x = rect.GetX()
            y = rect.GetY()
            width = rect.GetWidth()
            height = rect.GetHeight()

            # Colours based on event type
            fill = wx.Colour(STANDARD_EVENT_FILL)
            border = wx.Colour(STANDARD_EVENT_BORDER)
            if event.linkedTaskID is not None:
                fill = wx.Colour(TASK_EVENT_FILL)
                border = wx.Colour(TASK_EVENT_BORDER)
            elif event.isGoogleLinked:
                fill = wx.Colour(GOOGLE_LINKED_EVENT_FILL)
                border = wx.Colour(GOOGLE_LINKED_EVENT_BORDER)

            if (self.selected_event is event):
                fill = border
                border = wx.Colour(STANDARD_BLACK)

            dc.SetPen(wx.Pen(border, 1))
            dc.SetBrush(wx.Brush(fill))
            dc.DrawRoundedRectangle(x, y, width, height, 6)

            clip = wx.DCClipper(dc, x + 6, y + 4, width - 12, height - 8)
            dc.SetFont(title_font)
            dc.SetTextForeground(wx.Colour(DEFAULT_TEXT))
            dc.DrawText(event.title, x + 8, y + 5)
            dc.SetFont(meta_font)
            dc.SetTextForeground(wx.Colour(SECONDARY_TEXT))
            dc.DrawText(f"{event.start.strftime('%H:%M')} - {event.end.strftime('%H:%M')}", x + 8, y + 21)
            del clip

    def draw_task_preview(self, dc: wx.DC) -> None:
        if self.preview_task is None:
            return

        width = self.day_width - 12
        height = max(40, int(self.row_height) - 6)
        x = self.time_width + self.preview_day_index * self.day_width + 6
        y = int(self.preview_start_minutes / 60 * self.row_height) + 3
        label_text = self.preview_task.title
        duration_text = f"{self.preview_duration_minutes} min"

        border_colour = wx.Colour(TASK_EVENT_BORDER)
        fill_colour = wx.Colour(TASK_EVENT_FILL)
        text_colour = wx.Colour(DEFAULT_TEXT)

        dc.SetPen(wx.Pen(border_colour, 1))
        dc.SetBrush(wx.Brush(fill_colour))
        dc.DrawRoundedRectangle(x, y, width, height, 6)

        title_font = wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        meta_font = wx.Font(7, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)

        dc.SetFont(title_font)
        dc.SetTextForeground(text_colour)
        dc.DrawText(label_text, x + 8, y + 6)

        dc.SetFont(meta_font)
        dc.DrawText(duration_text, x + 8, y + 23)

    def draw_current_time_line(self, dc: wx.DC) -> None:
        now = datetime.now()
        if now.date() < self.week_start or now.date() >= self.week_start + timedelta(days=7):
            return

        day_index = (now.date() - self.week_start).days
        if day_index < 0 or day_index > 6:
            return

        minutes_from_midnight = now.hour * 60 + now.minute
        y : int = int((minutes_from_midnight / 60.0) * self.row_height)
        x_start = self.time_width + day_index * self.day_width
        x_end = x_start + self.day_width

        dc.SetPen(wx.Pen(wx.Colour(DEFAULT_TEXT), 1))
        dc.DrawLine(x_start, y, x_end, y)

        label = now.strftime("%H:%M")
        label_width, label_height = dc.GetTextExtent(label)
        label_x : int = int(x_end-12-label_width)
        label_y : int = int(y - label_height - 4)

        dc.SetBrush(wx.Brush(wx.Colour(255, 255, 255, 220)))
        dc.SetPen(wx.Pen(wx.Colour(DEFAULT_TEXT), 1))
        dc.DrawRectangle(label_x-4, label_y - 2, label_width+12, label_height + 4)
        dc.SetFont(wx.Font(8, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))
        dc.SetTextForeground(wx.Colour(DEFAULT_TEXT))
        dc.DrawText(label, label_x, label_y)

    def on_timer(self, _event: wx.TimerEvent) -> None:
        self.grid_panel.Refresh()
        self.header_panel.Refresh()

class MonthCalendarCanvas(wx.ScrolledWindow):
    def __init__(
        self,
        parent: wx.Window,
        on_new_event: Callable[[date, int], None],
        on_edit_event: Callable[[ScheduleEvent], None],
        on_delete_event: Callable[[ScheduleEvent], None],
        on_show_week_for_day: Callable[[date], None] | None = None,
    ):
        super().__init__(parent, style=wx.BORDER_NONE | wx.VSCROLL)
        self.on_show_week_for_day = on_show_week_for_day
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        self.SetScrollRate(10, 10)
        today = date.today()
        self.month_start = date(today.year, today.month, 1)
        self.events: list[ScheduleEvent] = []
        self.selected_event : ScheduleEvent | None = None
        self.on_new_event = on_new_event
        self.on_edit_event = on_edit_event
        self.on_delete_event = on_delete_event
        self.header_height = 42
        self.cell_width = 142
        self.cell_height = 112
        self.day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] # No Monwednesday :(
        self.Bind(wx.EVT_PAINT, self.on_paint)
        self.Bind(wx.EVT_SIZE, self.on_size)
        self.Bind(wx.EVT_LEFT_DCLICK, self.on_double_click)
        self.Bind(wx.EVT_RIGHT_DOWN, self.on_right_down)

    def set_month(self, month_start: date) -> None:
        self.month_start = date(month_start.year, month_start.month, 1)
        self.update_virtual_size()
        self.Refresh()

    def set_events(self, events: list[ScheduleEvent]) -> None:
        self.events = events
        self.Refresh()

    def on_size(self, event: wx.SizeEvent) -> None:
        self.update_virtual_size()
        self.Refresh()
        event.Skip()

    def update_virtual_size(self) -> None:
        available_width = max(self.GetClientSize().width, 0)
        self.cell_width = max(118, available_width // 7)
        self.cell_height = max(96, (max(self.GetClientSize().height, 620) - self.header_height) // 6)
        self.SetVirtualSize(wx.Size(self.cell_width * 7, self.header_height + self.cell_height * 6))

    def on_left_down(self, event: wx.MouseEvent) -> None:
        x, y = self.CalcUnscrolledPosition(event.GetPosition())
        self.selected_event = self.hit_test_event(x, y)

    def on_double_click(self, event: wx.MouseEvent) -> None:
        x, y = self.CalcUnscrolledPosition(event.GetPosition())
        selected_day = self.day_from_position(x, y)
        if selected_day:
            if self.on_show_week_for_day is not None:
                self.on_show_week_for_day(selected_day)
            else:
                self.on_new_event(selected_day, 9)

    def on_right_down(self, event: wx.MouseEvent) -> None:
        x, y = self.CalcUnscrolledPosition(event.GetPosition())
        selected_day = self.day_from_position(x, y)
        selected_event = self.hit_test_event(x, y)
        if not selected_day and not selected_event:
            event.Skip()
            return

        menu = wx.Menu()
        new_id = wx.Window.NewControlId()
        menu.Append(new_id, "New Event")
        menu.Bind(wx.EVT_MENU, lambda _event: self.on_new_event(selected_day or date.today(), 9), id=new_id)

        if selected_event:
            edit_id = wx.Window.NewControlId()
            delete_id = wx.Window.NewControlId()
            menu.AppendSeparator()
            menu.Append(edit_id, "Edit Event")
            menu.Append(delete_id, "Delete Event")
            menu.Bind(wx.EVT_MENU, lambda _event: self.on_edit_event(selected_event), id=edit_id)
            menu.Bind(wx.EVT_MENU, lambda _event: self.on_delete_event(selected_event), id=delete_id)

        self.PopupMenu(menu)
        menu.Destroy()

    def day_from_position(self, x: int, y: int) -> date | None:
        if y < self.header_height:
            return None
        column = min(6, max(0, x // self.cell_width))
        row = min(5, max(0, (y - self.header_height) // self.cell_height))
        return self.first_visible_day() + timedelta(days=row * 7 + column)

    def first_visible_day(self) -> date:
        return self.month_start - timedelta(days=self.month_start.weekday())

    def hit_test_event(self, x: int, y: int) -> ScheduleEvent | None:
        for rect, event in reversed(self.get_event_rects()):
            if rect.Contains(x, y):
                return event
        return None

    def get_event_rects(self) -> list[tuple[wx.Rect, ScheduleEvent]]:
        rects = []
        first_day = self.first_visible_day()
        last_day = first_day + timedelta(days=42)
        visible_counts: dict[date, int] = {}

        for event in sorted(self.events, key=lambda item: item.start):
            event_day = event.start.date()
            if event_day < first_day or event_day >= last_day:
                continue

            count = visible_counts.get(event_day, 0)
            visible_counts[event_day] = count + 1
            if count >= 4:
                continue

            offset = (event_day - first_day).days
            column = offset % 7
            row = offset // 7
            x = column * self.cell_width + 6
            y = self.header_height + row * self.cell_height + 30 + count * 20
            rects.append((wx.Rect(x, y, self.cell_width - 12, 17), event))

        return rects

    def on_paint(self, _event: wx.PaintEvent) -> None:
        dc = wx.AutoBufferedPaintDC(self)
        self.PrepareDC(dc)
        dc.SetBackground(wx.Brush(wx.Colour("#f7f8fb")))
        dc.Clear()
        self.draw_headers(dc)
        self.draw_grid(dc)
        self.draw_events(dc)

    def draw_headers(self, dc: wx.DC) -> None:
        dc.SetPen(wx.Pen(wx.Colour("#d7dbe3"), 1))
        dc.SetBrush(wx.Brush(wx.Colour("#ffffff")))
        dc.DrawRectangle(0, 0, self.cell_width * 7, self.header_height)

        header_font = wx.Font(9, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        dc.SetFont(header_font)
        dc.SetTextForeground(wx.Colour("#222733"))
        for column, day_name in enumerate(self.day_names):
            x = column * self.cell_width
            dc.DrawText(day_name, x + 10, 13)

    def draw_grid(self, dc: wx.DC) -> None:
        first_day = self.first_visible_day()
        today = date.today()
        day_font = wx.Font(9, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        outside_font = wx.Font(9, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)

        for row in range(6):
            for column in range(7):
                current_day = first_day + timedelta(days=row * 7 + column)
                x = column * self.cell_width
                y = self.header_height + row * self.cell_height
                fill = wx.Colour("#ffffff") if current_day.month == self.month_start.month else wx.Colour("#f0f2f6")
                if current_day == today:
                    fill = wx.Colour("#fff7df")

                dc.SetPen(wx.Pen(wx.Colour("#d7dbe3"), 1))
                dc.SetBrush(wx.Brush(fill))
                dc.DrawRectangle(x, y, self.cell_width, self.cell_height)
                dc.SetFont(day_font if current_day.month == self.month_start.month else outside_font)
                dc.SetTextForeground(wx.Colour("#222733") if current_day.month == self.month_start.month else wx.Colour("#858c99"))
                dc.DrawText(str(current_day.day), x + 10, y + 8)

    def draw_events(self, dc: wx.DC) -> None:
        title_font = wx.Font(7, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL)
        dc.SetFont(title_font)
        event_counts = self.count_events_by_day()

        for rect, event in self.get_event_rects():
            fill = wx.Colour(GOOGLE_LINKED_EVENT_FILL) if event.isGoogleLinked else wx.Colour(STANDARD_EVENT_FILL)
            border = wx.Colour(GOOGLE_LINKED_EVENT_BORDER) if event.isGoogleLinked else wx.Colour(STANDARD_EVENT_BORDER)
            dc.SetPen(wx.Pen(border, 1))
            dc.SetBrush(wx.Brush(fill))
            dc.DrawRoundedRectangle(rect.GetX(), rect.GetY(), rect.GetWidth(), rect.GetHeight(), 4)
            clip = wx.DCClipper(dc, rect.GetX() + 4, rect.GetY() + 2, rect.GetWidth() - 8, rect.GetHeight() - 4)
            dc.SetTextForeground(wx.Colour(DEFAULT_TEXT))
            dc.DrawText(f"{event.start.strftime('%H:%M')} {event.title}", rect.GetX() + 5, rect.GetY() + 2)
            del clip

        self.draw_overflow_counts(dc, event_counts)

    ''' I think this is leftover from when the AI tried to implement task preview in the monthly calendar view when I told it to do it in the schedule view
    def draw_task_preview(self, dc: wx.DC) -> None:
        if self.preview_task is None:
            return

        width = self.day_width - 12
        height = max(28, int(self.row_height) - 6)
        x = self.time_width + self.preview_day_index * self.day_width + 6
        y = self.header_height + int(self.preview_start_minutes / 60 * self.row_height) + 3
        colour = wx.Colour(97, 160, 85, 96)
        try:
            gc = wx.GraphicsContext.Create(dc)
            brush = gc.CreateBrush(wx.Brush(colour))
            gc.SetBrush(brush)
            gc.SetPen(wx.Pen(wx.Colour(97, 160, 85), 1))
            gc.DrawRoundedRectangle(x, y, width, height, 6)
        except Exception:
            dc.SetPen(wx.Pen(wx.Colour(97, 160, 85), 1))
            dc.SetBrush(wx.Brush(wx.Colour(200, 230, 200)))
            dc.DrawRoundedRectangle(x, y, width, height, 6)
    '''

    def count_events_by_day(self) -> dict[date, int]:
        counts: dict[date, int] = {}
        first_day = self.first_visible_day()
        last_day = first_day + timedelta(days=42)
        for event in self.events:
            event_day = event.start.date()
            if first_day <= event_day < last_day:
                counts[event_day] = counts.get(event_day, 0) + 1
        return counts

    def draw_overflow_counts(self, dc: wx.DC, event_counts: dict[date, int]) -> None:
        overflow_font = wx.Font(7, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD)
        dc.SetFont(overflow_font)
        dc.SetTextForeground(wx.Colour("#5f6776"))
        first_day = self.first_visible_day()
        for current_day, count in event_counts.items():
            if count <= 4:
                continue
            offset = (current_day - first_day).days
            column = offset % 7
            row = offset // 7
            x = column * self.cell_width + 10
            y = self.header_height + row * self.cell_height + 112
            dc.DrawText(f"+{count - 4} more", x, min(y, self.header_height + (row + 1) * self.cell_height - 18))


class TaskPanel(wx.Panel):
    def __init__(
        self,
        parent: wx.Window,
        on_change: Callable[[], None],
        store_tasks: Callable[[list[TaskItem]], None],
        on_create_event_from_task: Callable[[TaskItem, date | None, int | None], None],
        on_drop_task_to_schedule: Callable[[TaskItem, wx.Point], None],
        on_task_preview_move: Callable[[TaskItem | None, wx.Point | None], None],
        on_edit_task: Callable[[TaskItem], None],
    ):
        super().__init__(parent)
        self.tasks: list[TaskItem] = []
        self.on_change = on_change
        self.store_tasks = store_tasks
        self.on_create_event_from_task = on_create_event_from_task
        self.on_drop_task_to_schedule = on_drop_task_to_schedule
        self.on_task_preview_move = on_task_preview_move
        self.on_edit_task = on_edit_task
        self.dragged_task: TaskItem | None = None

        sizer = wx.BoxSizer(wx.VERTICAL)
        header = wx.StaticText(self, label="Tasks")
        header.SetFont(wx.Font(12, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))

        self.task_input = wx.TextCtrl(self, style=wx.TE_PROCESS_ENTER)
        self.task_input.SetHint("New task")
        self.task_list = wx.CheckListBox(self)
        add_button = wx.Button(self, label="Add")
        delete_button = wx.Button(self, label="Delete all completed")

        sizer.Add(header, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        sizer.Add(self.task_input, 0, wx.ALL | wx.EXPAND, 12)
        sizer.Add(add_button, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)
        sizer.Add(self.task_list, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)
        sizer.Add(delete_button, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)
        self.SetSizer(sizer)

        add_button.Bind(wx.EVT_BUTTON, self.generate_task)
        delete_button.Bind(wx.EVT_BUTTON, self.delete_all_completed)
        self.task_input.Bind(wx.EVT_TEXT_ENTER, self.generate_task)
        self.task_list.Bind(wx.EVT_CHECKLISTBOX, self.toggle_task)
        self.task_list.Bind(wx.EVT_LEFT_DOWN, self.on_task_begin_drag)
        self.task_list.Bind(wx.EVT_LEFT_UP, self.on_task_drop)
        self.task_list.Bind(wx.EVT_MOTION, self.on_task_drag_motion)
        self.task_list.Bind(wx.EVT_LEFT_DCLICK, self.on_task_double_click)
        self.task_list.Bind(wx.EVT_LEFT_DOWN, self.on_task_left_click)
        self.task_list.Bind(wx.EVT_CONTEXT_MENU, self.on_task_right_click)

    def on_task_begin_drag(self, event: wx.MouseEvent) -> None:
        selection = self.task_list.GetSelection()
        if selection != wx.NOT_FOUND and selection < len(self.tasks):
            self.dragged_task = self.tasks[selection]
            if not self.task_list.HasCapture():
                self.task_list.CaptureMouse()
            if self.on_task_preview_move is not None:
                self.on_task_preview_move(self.dragged_task, wx.GetMousePosition())
        event.Skip()

    def on_task_drag_motion(self, event: wx.MouseEvent) -> None:
        if self.dragged_task is not None and event.LeftIsDown() and self.on_task_preview_move is not None:
            self.on_task_preview_move(self.dragged_task, wx.GetMousePosition())
        event.Skip()

    def on_task_drop(self, event: wx.MouseEvent) -> None:
        if self.dragged_task is not None and self.on_drop_task_to_schedule is not None:
            self.on_drop_task_to_schedule(self.dragged_task, wx.GetMousePosition())
        self.dragged_task = None
        if self.on_task_preview_move is not None:
            self.on_task_preview_move(None, None)
        try:
            if self.task_list.HasCapture():
                self.task_list.ReleaseMouse()
        except Exception:
            pass
        event.Skip()

    def on_task_double_click(self, event: wx.MouseEvent) -> None:
        selection = self.task_list.GetSelection()
        if selection != wx.NOT_FOUND:
            if self.tasks[selection] is not None:
                self.on_edit_task(self.tasks[selection])
            #self.on_create_event_from_task(self.tasks[selection], None, None) # used to automatically create event on double click
        else: 
            self.generate_task(event) # create new task
            self.on_edit_task(self.tasks[-1]) #edit the last task, since we just created it
        event.Skip()

    def on_task_left_click(self, event: wx.MouseEvent) -> None:
        event.Skip()

    def on_task_right_click(self, event: wx.ContextMenuEvent) -> None:
        selection = self.task_list.GetSelection()
        menu = wx.Menu()
        
        # New Task option
        new_task_id = wx.Window.NewControlId()
        menu.Append(new_task_id, "New Task")
        menu.Bind(wx.EVT_MENU, lambda _event: self.generate_task(_event, "New Task") , id=new_task_id)

        if selection != wx.NOT_FOUND and selection < len(self.tasks):
            menu.AppendSeparator()
            task = self.tasks[selection]
            
            # Edit task option
            edit_task_id = wx.Window.NewControlId()
            menu.Append(edit_task_id, "Edit Task")
            menu.Bind(wx.EVT_MENU, lambda _event, task=task: self.on_edit_task(task), id=edit_task_id)

            # Duplicate
            duplicate_task_id = wx.Window.NewControlId()
            menu.Append(duplicate_task_id, "Duplicate Task")
            menu.Bind(wx.EVT_MENU, lambda _event, task=task: self.add_task(task.copy()), id=duplicate_task_id)

            # Delete task option
            delete_task_id = wx.Window.NewControlId()
            menu.Append(delete_task_id, "Delete Task")
            menu.Bind(wx.EVT_MENU, lambda _event: self.delete_selected(_event), id=delete_task_id)

            # Delete task but handle recurrence
            if task.recurrence is not None:
                delete_w_reccur_id = wx.Window.NewControlId()
                menu.Append(delete_w_reccur_id, "Delete And Recur Task")
                menu.Bind(wx.EVT_MENU, lambda _event: self.delete_selected(_event, True), id=delete_w_reccur_id)


        click_pos = event.GetPosition()
        if click_pos == wx.Point(-1, -1):
            click_pos = self.task_list.ScreenToClient(wx.GetMousePosition())
        else:
            click_pos = self.task_list.ScreenToClient(click_pos)

        self.task_list.PopupMenu(menu, click_pos)

    def set_tasks(self, tasks: list[TaskItem]) -> None:
        self.tasks = tasks
        added_tasks = 0
        for i in range(len(tasks)):
            task = self.tasks[i]
            if (not task.done) and (not task.alreadyRecurred) and (task.recurrence is not None) and ((task.due is not None) and (task.due < datetime.today().astimezone())):
                print("Adding new task from recurrence: ", task.title, ", due: ", task.due, ", recurrence: ", task.recurrence, ", done: ", task.done)
                self.add_task(task.copy())
                task.alreadyRecurred = True
                added_tasks +=1
        print("Added new tasks: ", added_tasks)
        self.refresh()

    def refresh(self) -> None:
        self.task_list.Clear()
        for index, task in enumerate(self.tasks):
            label = task.title if not task.due else f"{task.title}  ({task.due})"
            self.task_list.Append(label)
            self.task_list.Check(index, task.done)

    def generate_task(self, _event: wx.Event, title : str | None = None) -> None:
        if title is None: # if no provided title in command, use the provided value in the task input
            title = self.task_input.GetValue().strip()
        
        if not title:
            return
        self.add_task(TaskItem(title=title))
        self.on_edit_task(self.tasks[-1]) #since tasks are appended to the end of the list by add_task(), just get the final one in the list
    
    def add_task(self, task : TaskItem) -> None:
        self.tasks.append(task)
        self.task_input.Clear()
        self.refresh()
        self.on_change()

    def delete_selected(self, _event: wx.Event, handleRecurrence : bool = False) -> None:
        selection = self.task_list.GetSelection()
        if selection == wx.NOT_FOUND:
            return
        selected_task = self.tasks[selection]
        if handleRecurrence and selected_task.recurrence:
            self.add_task(selected_task.copy())
        del self.tasks[selection]
        self.refresh()
        self.on_change()

    def delete_all_completed(self, _event: wx.Event) -> None:
        incomplete_tasks = [task for task in self.tasks if not task.done] #O(n) instead of O(n^2) by using list comprehension instead of removing from the list while iterating
        self.tasks = incomplete_tasks
        self.store_tasks(self.tasks)
        self.refresh()
        self.on_change()

    def toggle_task(self, event: wx.CommandEvent) -> None:
        index = event.GetSelection()
        selectedTask = self.tasks[index]
        selectedTask.done = self.task_list.IsChecked(index)
        if selectedTask.done and (selectedTask.recurrence is not None) and (not selectedTask.alreadyRecurred):
            copied_task = selectedTask.copy()
            print("Copied task: ", copied_task.title, ", copy is done?", copied_task.done)
            self.add_task(copied_task)
            selectedTask.alreadyRecurred = True
        self.refresh()
        self.on_change()
    
    '''I'm not sure if this will ever be useful, but it's here
    def complete_task(self, event: wx.CommandEvent) -> None:
        index = event.GetSelection()
        self.tasks[index].done = True
        self.task_list.Check(index, True)
        self.on_change()
    '''

        


class SchedulerFrame(wx.Frame):
    def __init__(self):
        super().__init__(None, title=APP_TITLE, size=(1180, 760)) #type:ignore
        self.storage = AppStorage(DATA_FILE)
        self.local_events, self.tasks = self.storage.load()
        self.google_client = GoogleCalendarClient(CREDENTIALS_FILE, TOKEN_FILE)
        self.google_events: list[ScheduleEvent] = []
        self.current_week = start_of_week()
        self.current_month = date.today().replace(day=1)
        self.current_view = VIEW_WEEK
        self.task_panel_side = TASK_PANEL_RIGHT
        self.task_panel_width = TASK_PANEL_DEFAULT_WIDTH

        self.build_ui()
        self.refresh_title()
        self.refresh_schedule()

    def getEventByID(self, event_id: str) -> ScheduleEvent | None:
        for event in self.local_events + self.google_events:
            if event.event_id == event_id:
                return event
        return None
    
    def getTaskByID(self, task_id: str) -> TaskItem | None:
        for task in self.tasks:
            if task.task_id == task_id:
                return task
        return None

    def build_ui(self) -> None:
        root = wx.Panel(self)
        root_sizer = wx.BoxSizer(wx.VERTICAL)
        toolbar = wx.BoxSizer(wx.HORIZONTAL)

        previous_button = wx.Button(root, label="<")
        today_button = wx.Button(root, label="Today")
        next_button = wx.Button(root, label=">")
        new_button = wx.Button(root, label="New event")
        sync_button = wx.Button(root, label="Sync Google")
        connect_button = wx.Button(root, label="Connect Google")
        self.week_label = wx.StaticText(root, label="")
        self.week_label.SetFont(wx.Font(11, wx.FONTFAMILY_DEFAULT, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_BOLD))

        toolbar.Add(previous_button, 0, wx.RIGHT, 6)
        toolbar.Add(today_button, 0, wx.RIGHT, 6)
        toolbar.Add(next_button, 0, wx.RIGHT, 14)
        toolbar.Add(self.week_label, 1, wx.ALIGN_CENTER_VERTICAL)
        toolbar.Add(new_button, 0, wx.RIGHT, 6)
        toolbar.Add(sync_button, 0, wx.RIGHT, 6)
        toolbar.Add(connect_button, 0)

        self.body = wx.SplitterWindow(root, style=wx.SP_LIVE_UPDATE)
        self.calendar_panel = wx.Panel(self.body)
        calendar_sizer = wx.BoxSizer(wx.VERTICAL)
        self.schedule = ScheduleCanvas(
            self.calendar_panel,
            self.new_event_dialog,
            self.open_existing_event_dialog,
            self.handle_event_drag_changed,
            self.delete_event,
            self.copy_event,
            self.paste_event
        )
        self.month_calendar = MonthCalendarCanvas(
            self.calendar_panel,
            self.new_event_dialog, #type:ignore
            self.open_existing_event_dialog,
            self.delete_event,
            self.show_week_for_day,
        )
        calendar_sizer.Add(self.schedule, 1, wx.EXPAND)
        calendar_sizer.Add(self.month_calendar, 1, wx.EXPAND)
        self.calendar_panel.SetSizer(calendar_sizer)
        self.month_calendar.Hide()
        self.task_panel = TaskPanel(
            self.body,
            self.save,
            self.store_tasks,
            self.create_event_from_task,
            self.handle_task_drop_to_schedule,
            self.schedule.set_task_preview,
            self.edit_task,
        )
        self.task_panel.set_tasks(self.tasks)
        self.body.SplitVertically(self.calendar_panel, self.task_panel, sashPosition=880)
        self.body.SetMinimumPaneSize(TASK_PANEL_MIN_WIDTH)

        root_sizer.Add(toolbar, 0, wx.ALL | wx.EXPAND, 10)
        root_sizer.Add(self.body, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        root.SetSizer(root_sizer)

        previous_button.Bind(wx.EVT_BUTTON, lambda _event: self.change_period(-1))
        today_button.Bind(wx.EVT_BUTTON, lambda _event: self.set_today())
        next_button.Bind(wx.EVT_BUTTON, lambda _event: self.change_period(1))
        new_button.Bind(wx.EVT_BUTTON, lambda _event: self.new_event_dialog(date.today(), 9))
        sync_button.Bind(wx.EVT_BUTTON, lambda _event: self.sync_google())
        connect_button.Bind(wx.EVT_BUTTON, lambda _event: self.connect_google())
        # Global key handling for shortcuts (Delete, Ctrl+C, Ctrl+V)
        self.Bind(wx.EVT_CHAR_HOOK, self.on_key_down)

        menubar = wx.MenuBar()
        file_menu = wx.Menu()
        file_menu.Append(wx.ID_NEW, "New event\tCtrl+N")
        file_menu.Append(wx.ID_SAVE, "Save\tCtrl+S")
        file_menu.AppendSeparator()
        file_menu.Append(wx.ID_EXIT, "Exit")
        menubar.Append(file_menu, "File")
        view_menu = wx.Menu()
        self.week_view_id = wx.NewIdRef()
        self.month_view_id = wx.NewIdRef()
        self.task_panel_left_id = wx.NewIdRef()
        self.task_panel_right_id = wx.NewIdRef()
        view_menu.AppendRadioItem(self.week_view_id, "Week view")
        view_menu.AppendRadioItem(self.month_view_id, "Month view")
        view_menu.Check(self.week_view_id, True)
        view_menu.AppendSeparator()
        view_menu.AppendRadioItem(self.task_panel_left_id, "Task panel on left")
        view_menu.AppendRadioItem(self.task_panel_right_id, "Task panel on right")
        view_menu.Check(self.task_panel_right_id, True)
        menubar.Append(view_menu, "View")
        self.SetMenuBar(menubar)
        self.Bind(wx.EVT_MENU, lambda _event: self.new_event_dialog(date.today(), 9), id=wx.ID_NEW)
        self.Bind(wx.EVT_MENU, lambda _event: self.save(), id=wx.ID_SAVE)
        self.Bind(wx.EVT_MENU, lambda _event: self.Close(), id=wx.ID_EXIT)
        self.Bind(wx.EVT_MENU, lambda _event: self.set_calendar_view(VIEW_WEEK), id=self.week_view_id)
        self.Bind(wx.EVT_MENU, lambda _event: self.set_calendar_view(VIEW_MONTH), id=self.month_view_id)
        self.Bind(wx.EVT_MENU, lambda _event: self.set_task_panel_side(TASK_PANEL_LEFT), id=self.task_panel_left_id)
        self.Bind(wx.EVT_MENU, lambda _event: self.set_task_panel_side(TASK_PANEL_RIGHT), id=self.task_panel_right_id)
        self.Bind(wx.EVT_CLOSE, self.on_close)

    def set_calendar_view(self, view_name: str) -> None:
        if view_name == self.current_view:
            return

        self.current_view = view_name
        if view_name == VIEW_MONTH:
            self.current_month = date(self.current_week.year, self.current_week.month, 1)
            self.schedule.Hide()
            self.month_calendar.Show()
        else:
            self.current_week = start_of_week(self.current_month)
            self.month_calendar.Hide()
            self.schedule.Show()

        menubar = self.GetMenuBar()
        menubar.Check(self.week_view_id, view_name == VIEW_WEEK)
        menubar.Check(self.month_view_id, view_name == VIEW_MONTH)
        self.calendar_panel.Layout()
        self.refresh_schedule()

    def set_task_panel_side(self, side: str) -> None:
        if side == self.task_panel_side:
            return

        self.remember_task_panel_width()
        self.task_panel_side = side
        self.body.Unsplit()
        panel_width = self.clamp_task_panel_width(self.task_panel_width)

        if side == TASK_PANEL_LEFT:
            self.body.SplitVertically(self.task_panel, self.calendar_panel, sashPosition=panel_width)
        else:
            self.body.SplitVertically(
                self.calendar_panel,
                self.task_panel,
                sashPosition=self.body.GetClientSize().width - panel_width,
            )

        menubar = self.GetMenuBar()
        menubar.Check(self.task_panel_left_id, side == TASK_PANEL_LEFT)
        menubar.Check(self.task_panel_right_id, side == TASK_PANEL_RIGHT)
        self.body.Layout()

    def remember_task_panel_width(self) -> None:
        client_width = self.body.GetClientSize().width
        sash_position = self.body.GetSashPosition()
        if self.task_panel_side == TASK_PANEL_LEFT:
            panel_width = sash_position
        else:
            panel_width = client_width - sash_position
        self.task_panel_width = self.clamp_task_panel_width(panel_width)

    def clamp_task_panel_width(self, panel_width: int) -> int:
        client_width = self.body.GetClientSize().width
        maximum_width = max(TASK_PANEL_MIN_WIDTH, client_width - TASK_PANEL_MIN_WIDTH)
        return min(max(TASK_PANEL_MIN_WIDTH, panel_width), maximum_width)

    def refresh_title(self) -> None:
        if self.current_view == VIEW_MONTH:
            self.week_label.SetLabel(self.current_month.strftime("%B %Y"))
            return

        week_end = self.current_week + timedelta(days=6)
        self.week_label.SetLabel(f"{self.current_week.strftime('%b %d')} - {week_end.strftime('%b %d, %Y')}")

    def refresh_schedule(self) -> None:
        all_events = self.local_events + self.google_events
        self.schedule.set_week(self.current_week)
        self.schedule.set_events(all_events)
        self.month_calendar.set_month(self.current_month)
        self.month_calendar.set_events(all_events)
        self.refresh_title()

    def set_week(self, week_start_value: date) -> None:
        self.current_week = week_start_value
        self.current_month = date(week_start_value.year, week_start_value.month, 1)
        self.refresh_schedule()
        if self.google_client.is_connected():
            self.sync_google(show_success=False)

    def change_week(self, delta_weeks: int) -> None:
        self.set_week(self.current_week + timedelta(days=delta_weeks * 7))

    def set_today(self) -> None:
        if self.current_view == VIEW_MONTH:
            self.set_month(date.today().replace(day=1))
        else:
            self.set_week(start_of_week())

    def change_period(self, delta: int) -> None:
        if self.current_view == VIEW_MONTH:
            self.set_month(self.shift_month(self.current_month, delta))
        else:
            self.change_week(delta)

    def set_month(self, month_start_value: date) -> None:
        self.current_month = date(month_start_value.year, month_start_value.month, 1)
        self.current_week = start_of_week(self.current_month)
        self.refresh_schedule()
        if self.google_client.is_connected():
            self.sync_google(show_success=False)

    def show_week_for_day(self, target_day: date) -> None:
        self.current_week = start_of_week(target_day)
        self.current_view = VIEW_WEEK
        self.month_calendar.Hide()
        self.schedule.Show()
        menubar = self.GetMenuBar()
        menubar.Check(self.week_view_id, True)
        menubar.Check(self.month_view_id, False)
        self.refresh_schedule()

    @staticmethod
    def shift_month(month_start_value: date, delta_months: int) -> date:
        month_index = month_start_value.month - 1 + delta_months
        year = month_start_value.year + month_index // 12
        month = month_index % 12 + 1
        _weekday, days_in_month = calendar.monthrange(year, month)
        return date(year, month, min(month_start_value.day, days_in_month))

    def store_tasks(self, tasks: list[TaskItem]) -> None:
        self.tasks = tasks
        self.save()

    def create_event_from_task(self, task: TaskItem, initial_day: date | None = None, initial_hour: int | None = None, initial_minute: int = 0) -> None:
        if initial_day is None:
            initial_day = date.today()
        if initial_hour is None:
            initial_hour = datetime.now().hour
        event = self.new_event_dialog(initial_day, initial_hour, initial_minute = initial_minute, eventTitle = task.title)
        if event is not None:
            event.linkedTaskID = task.task_id

    def handle_task_drop_to_schedule(self, task: TaskItem, screen_pos: wx.Point) -> None:
        if not self.schedule.IsShown():
            return

        grid_pos = self.schedule.grid_panel.ScreenToClient(screen_pos)
        if not self.schedule.grid_panel.GetClientRect().Contains(grid_pos):
            return

        unscrolled_pos = self.schedule.grid_panel.CalcUnscrolledPosition(grid_pos)
        day_index = self.schedule.day_index_from_x(unscrolled_pos.x)
        minutes = self.schedule.minutes_from_y(unscrolled_pos.y)
        hour = minutes_to_hour(minutes)
        approximate_minute = rounded_quarter_hour(minutes)
        target_day = self.schedule.week_start + timedelta(days=day_index)
        self.create_event_from_task(task, target_day, hour, approximate_minute)

    def edit_task(self, task: TaskItem) -> None:
        dialog = TaskDialog(self, "Edit Task", task)
        try:
            if dialog.ShowModal() != wx.ID_OK:
                return
            try:
                edited_task = dialog.get_task()
            except ValueError as exc:
                wx.MessageBox(str(exc), "Task needs a fix", wx.OK | wx.ICON_WARNING)
                return
            # Update the task in-place
            task.title = edited_task.title
            task.priority = edited_task.priority
            task.due = edited_task.due
            task.recurrence = edited_task.recurrence
            self.save()
            self.task_panel.refresh()
        finally:
            dialog.Destroy()

    def add_event(self, event : ScheduleEvent, add_to_google : bool = False) -> None:
        if add_to_google:
            try:
                created = self.google_client.create_event(event)
                self.google_events.append(created)
            except Exception as exc:
                wx.MessageBox(str(exc), "Google Calendar error", wx.OK | wx.ICON_ERROR)
                return None
        else:
            self.local_events.append(event)
        self.save()
        self.refresh_schedule()

    def new_event_dialog(self, initial_day: date, initial_hour: int, initial_minute: int = 0, eventTitle: str = "New Event") -> None | ScheduleEvent:
        dialog = EventDialog(
            self,
            title="Create New Event",
            initial_day=initial_day,
            initial_hour=initial_hour,
            initial_minute=initial_minute,
            google_enabled=self.google_client.is_connected(),
            event_title=eventTitle
        )
        try:
            if dialog.ShowModal() != wx.ID_OK:
                return None
            try:
                event, add_to_google = dialog.get_event()
            except ValueError as exc:
                wx.MessageBox(str(exc), "Event needs a fix", wx.OK | wx.ICON_WARNING)
                return None

            self.add_event(event, add_to_google)
            return event
        finally:
            dialog.Destroy()

    def open_existing_event_dialog(self, selected_event: ScheduleEvent) -> None:
        dialog = EventDialog(
            self,
            "Edit event",
            initial_day=selected_event.start.date(),
            initial_hour=selected_event.start.hour,
            google_enabled=self.google_client.is_connected(),
            event=selected_event,
        )
        try:
            if dialog.ShowModal() != wx.ID_OK:
                return
            try:
                edited_event, _add_to_google = dialog.get_event()
            except ValueError as exc:
                wx.MessageBox(str(exc), "Event needs a fix", wx.OK | wx.ICON_WARNING)
                return

            if selected_event.isGoogleLinked:
                try:
                    edited_event.isGoogleLinked = True
                    self.google_client.update_event(edited_event)
                    self.replace_event(self.google_events, edited_event)
                except Exception as exc:
                    wx.MessageBox(str(exc), "Google Calendar error", wx.OK | wx.ICON_ERROR)
                    return
            else:
                edited_event.isGoogleLinked = False
                self.replace_event(self.local_events, edited_event)

            self.save()
            self.refresh_schedule()
        finally:
            dialog.Destroy()

    def copy_event(self, event: ScheduleEvent):
        self._clipboard_event = copy.deepcopy(event)

    def paste_event(self, start_time: datetime):
        if self._clipboard_event:
            src = copy.deepcopy(self._clipboard_event)
            src.event_id = str(uuid.uuid4())
            duration = src.end - src.start
            src.start = start_time
            src.end = start_time + duration
            self.add_event(src)

    def on_key_down(self, event: wx.KeyEvent) -> None:
        keycode = event.GetKeyCode()

        # Delete selected event
        if keycode == wx.WXK_DELETE:
            if self.schedule.selected_event:
                self.delete_event(self.schedule.selected_event)
                return

        # Copy / Paste
        if event.ControlDown():
            # Ctrl+C: copy
            if keycode in (ord("C"), ord("c")):
                if self.schedule.selected_event:
                    self.copy_event(self.schedule.selected_event)
                return
            # Ctrl+V: paste (duplicate)
            if keycode in (ord("V"), ord("v")):
                grid_pos = self.schedule.grid_panel.ScreenToClient(wx.GetMousePosition())
                if not self.schedule.grid_panel.GetClientRect().Contains(grid_pos):
                    return
                x, y = self.schedule.grid_panel.CalcUnscrolledPosition(grid_pos)
                day = self.schedule.day_index_from_x(x)
                minutes = self.schedule.minutes_from_y(y)
                start_time = self.schedule.datetime_from_grid(day, minutes)
                self.paste_event(start_time)
                return

        event.Skip()

    @staticmethod
    def replace_event(events: list[ScheduleEvent], edited_event: ScheduleEvent) -> None:
        for index, event in enumerate(events):
            if event.event_id == edited_event.event_id:
                events[index] = edited_event
                return

    def handle_event_drag_changed(
        self,
        selected_event: ScheduleEvent,
        _original_start: datetime,
        _original_end: datetime,
    ) -> bool:
        if selected_event.isGoogleLinked:
            try:
                self.google_client.update_event(selected_event)
            except Exception as exc:
                wx.MessageBox(str(exc), "Google Calendar error", wx.OK | wx.ICON_ERROR)
                return False
        else:
            selected_event.isGoogleLinked = False

        self.save()
        self.refresh_schedule()
        return True

    def delete_event(self, selected_event: ScheduleEvent) -> None:
        response = wx.MessageBox(
            f"Delete '{selected_event.title}'?",
            "Delete event",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
            self,
        )
        if response != wx.YES:
            return

        if selected_event.isGoogleLinked:
            try:
                self.google_client.delete_event(selected_event)
            except Exception as exc:
                wx.MessageBox(str(exc), "Google Calendar error", wx.OK | wx.ICON_ERROR)
                return
            self.google_events = [
                event for event in self.google_events if event.event_id != selected_event.event_id
            ]
        else:
            self.local_events = [
                event for event in self.local_events if event.event_id != selected_event.event_id
            ]

        self.save()
        self.refresh_schedule()

    def connect_google(self) -> None:
        try:
            self.google_client.connect()
            self.sync_google(show_success=False)
            wx.MessageBox("Google Calendar connected.", APP_TITLE, wx.OK | wx.ICON_INFORMATION)
        except Exception as exc:
            wx.MessageBox(str(exc), "Google Calendar setup", wx.OK | wx.ICON_WARNING)

    def sync_google(self, show_success: bool = True) -> None:
        try:
            self.google_events = self.google_client.list_events(self.current_week)
            self.refresh_schedule()
            if show_success:
                wx.MessageBox("Google Calendar synced.", APP_TITLE, wx.OK | wx.ICON_INFORMATION)
        except Exception as exc:
            wx.MessageBox(str(exc), "Google Calendar sync", wx.OK | wx.ICON_WARNING)

    def save(self) -> None:
        self.storage.save(self.local_events, self.tasks)

    def on_close(self, event: wx.CloseEvent) -> None:
        self.save()
        event.Skip()


class SchedulerApp(wx.App):
    def OnInit(self) -> bool:
        frame = SchedulerFrame()
        frame.Show()
        return True


if __name__ == "__main__":
    app = SchedulerApp(False)
    app.MainLoop()
