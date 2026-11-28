# -*- coding: utf-8 -*-
"""
Rocket Telemetry — Android версия (Kivy)
Дизайн: тёмный фон, оранжевый акцент, карточки и «пилюли».
Приёмник подключается по USB-OTG (usb4a + usbserial4a).
На ПК для отладки работает через pyserial.

Протокол и парсер — из высотомер_v18_2beta.py (Ax/Az поменяны местами, как там).
"""

import os
import sys
import time
import datetime
import threading
from collections import deque

from kivy.app import App
from kivy.animation import Animation
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, RoundedRectangle, Line, Ellipse
from kivy.metrics import dp, sp
from kivy.properties import NumericProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.widget import Widget
from kivy.utils import get_color_from_hex as hexc, platform

# ==================== КОНСТАНТЫ ====================
TEAM_ID = "CB56"
TELEMET_LEN = 32
BAUD_RATE = 9600

# ==================== ПАЛИТРА ====================
BG = "#0C0C0E"
CARD = "#26262B"
INPUT = "#0F0F11"
ORANGE = "#FF7512"
GREY = "#858585"
WHITE = "#FAFAFA"
TEXT2 = "#B5B5BA"
DANGER = "#FF5A4F"
GRID = "#3A3A40"
C_ALT = "#FF7512"
C_SPEED = "#FAFAFA"
C_AX = "#FFB84D"
C_AY = "#9A9AA0"
C_AZ = "#FF5E3A"

Window.clearcolor = hexc(BG)


# ==================== ПАРСЕР ПРОТОКОЛА (из оригинала) ====================
def parse_frame(d):
    """Разбор 32-байтного 7-битного кадра. Возвращает dict."""
    r = {}
    r["Time_ms"] = (
        ((d[3] >> 2) & 0x1F) | ((d[4] << 5) & 0xFE0) |
        ((d[5] << 12) & 0x7F000) | ((d[6] << 19) & 0xF80000)
    )

    alt = (
        ((d[6] >> 5) & 0x03) | ((d[7] << 2) & 0x1FC) | ((d[8] << 9) & 0xFE00) |
        ((d[9] << 16) & 0x7F0000) | ((d[10] << 23) & 0x800000)
    )
    if alt > (1 << 23):
        alt -= (1 << 24)
    r["Altitude_cm"] = alt

    az = (((d[10] >> 1) & 0x3F) | ((d[11] << 6) & 0x1FC0) | ((d[12] << 13) & 0xE000))
    if az > (1 << 15):
        az -= (1 << 16)
    r["Az_mg"] = az

    ay = (((d[12] >> 3) & 0x0F) | ((d[13] << 4) & 0x7F0) | ((d[14] << 11) & 0xF800))
    if ay > (1 << 15):
        ay -= (1 << 16)
    r["Ay_mg"] = ay

    ax = (((d[14] >> 5) & 0x03) | ((d[15] << 2) & 0x1FC) | ((d[16] << 9) & 0xFE00))
    if ax > (1 << 15):
        ax -= (1 << 16)
    r["Ax_mg"] = ax

    r["Start_flag"] = d[17] & 0x01
    r["Apogee_flag"] = (d[17] >> 1) & 0x01
    r["Parachute_flag"] = (d[17] >> 2) & 0x01
    r["MGM_flag"] = (d[17] >> 3) & 0x01
    r["Landing_flag"] = (d[17] >> 4) & 0x01

    r["GPS_lat"] = (
        (d[18] & 0x7F) | ((d[19] << 7) & 0x3F80) | ((d[20] << 14) & 0x1FC000) |
        ((d[21] << 21) & 0xFE00000) | ((d[22] << 28) & 0xF0000000)
    ) / 10000

    r["GPS_lon"] = (
        ((d[22] >> 4) & 0x07) | ((d[23] << 3) & 0x3F8) | ((d[24] << 10) & 0x1FC00) |
        ((d[25] << 17) & 0xFE0000) | ((d[26] << 24) & 0x7F000000) |
        ((d[27] << 31) & 0x80000000)
    ) / 10000

    r["GPS_data_valid"] = (d[27] >> 1) & 0x01
    r["NS"] = "S" if ((d[27] >> 2) & 0x01) else "N"
    r["WE"] = "E" if ((d[27] >> 3) & 0x01) else "W"
    r["TeamID"] = "".join(chr(d[i] & 0x7F) for i in (28, 29, 30, 31))
    return r


# ==================== COM / USB ====================
class UsbPermissionPending(Exception):
    pass


def open_port(baud):
    """Android: USB-OTG через usb4a/usbserial4a. ПК: pyserial."""
    if platform == "android":
        from usb4a import usb
        from usbserial4a import serial4a
        devices = usb.get_usb_device_list()
        if not devices:
            raise RuntimeError("USB-устройство не найдено. Проверьте OTG-кабель.")
        dev = devices[0]
        if not usb.has_usb_permission(dev):
            usb.request_usb_permission(dev)
            raise UsbPermissionPending()
        return serial4a.get_serial_port(dev.getDeviceName(), baud, 8, "N", 1, timeout=1)

    import serial
    import serial.tools.list_ports
    port = os.environ.get("TELEMETRY_PORT")
    if not port:
        ports = sorted(serial.tools.list_ports.comports(), key=lambda p: p.device)
        if not ports:
            raise RuntimeError("COM-порты не найдены (задайте TELEMETRY_PORT)")
        port = ports[0].device
    return serial.Serial(port=port, baudrate=baud, timeout=1)


def data_dir():
    """Папка для CSV. На Android — Android/data/<пакет>/files (видна по USB)."""
    if platform == "android":
        try:
            from jnius import autoclass
            act = autoclass("org.kivy.android.PythonActivity").mActivity
            d = act.getExternalFilesDir(None)
            if d is not None:
                return os.path.join(d.getAbsolutePath(), "flight_data")
        except Exception:
            pass
    return os.path.join(App.get_running_app().user_data_dir, "flight_data")


# ==================== ПРИЁМНИК (поток) ====================
class Receiver(threading.Thread):
    def __init__(self, ser, on_frame, on_text, log):
        super().__init__(daemon=True)
        self.ser = ser
        self.on_frame = on_frame
        self.on_text = on_text
        self.log = log
        self.stop_event = threading.Event()
        self._pending_cmd = None
        self._lock = threading.Lock()

    def send(self, cmd):
        """Команда уйдёт после ближайшего принятого сообщения (как в оригинале)."""
        with self._lock:
            if self._pending_cmd is None:
                self._pending_cmd = cmd
                return True
        return False

    def _read_byte(self):
        b = self.ser.read(1)
        return b[0] if b else 0

    def _readline(self, limit=80):
        buf = bytearray()
        while len(buf) < limit and not self.stop_event.is_set():
            b = self.ser.read(1)
            if not b:
                break
            if b == b"\n":
                break
            buf += b
        return buf.decode("utf-8", errors="ignore").strip()

    def _flush_tx(self):
        with self._lock:
            cmd, self._pending_cmd = self._pending_cmd, None
        if cmd:
            try:
                self.ser.write(cmd.encode("utf-8"))
                self.log(f"TX: {cmd}")
            except Exception as e:
                self.log(f"Ошибка TX: {e}")

    def run(self):
        self.log("Приём данных запущен")
        int_dat = 0
        while not self.stop_event.is_set():
            try:
                while (int_dat & 0x80) == 0:
                    if self.stop_event.is_set():
                        return
                    int_dat = self._read_byte()

                data = [int_dat]
                msg_type = int_dat

                if msg_type == 0x80:
                    corrupted = False
                    for _ in range(TELEMET_LEN - 1):
                        v = self._read_byte()
                        data.append(v)
                        if v & 0x80:
                            self.log("err: кадр телеметрии повреждён")
                            int_dat = v
                            corrupted = True
                            break
                    if corrupted:
                        continue
                    self.on_frame(parse_frame(data))
                    self._flush_tx()
                elif msg_type == 0xC0:
                    self.on_text(self._readline())
                    self._flush_tx()

                int_dat = 0
            except Exception as e:
                if self.stop_event.is_set():
                    return
                self.log(f"Ошибка RX: {e}")
                time.sleep(0.2)
        self.log("Приём данных остановлен")

    def stop(self):
        self.stop_event.set()
        try:
            self.ser.close()
        except Exception:
            pass


# ==================== ВИДЖЕТЫ ====================
def _bind_text_size(lbl):
    lbl.bind(size=lambda i, s: setattr(i, "text_size", s))


class Card(BoxLayout):
    """Скруглённая карточка: заливка и/или оранжевый контур."""

    def __init__(self, fill=CARD, outline=None, radius=24, **kw):
        super().__init__(**kw)
        self._r = dp(radius)
        with self.canvas.before:
            self._fc = Color(*(hexc(fill) if fill else (0, 0, 0, 0)))
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._r])
            self._oc = Color(*(hexc(outline) if outline else (0, 0, 0, 0)))
            self._line = Line(rounded_rectangle=(self.x, self.y, self.width, self.height, self._r),
                              width=dp(1.3))
        self.bind(pos=self._upd, size=self._upd)

    def _upd(self, *a):
        self._rect.pos = self.pos
        self._rect.size = self.size
        self._line.rounded_rectangle = (self.x, self.y, self.width, self.height, self._r)


class PillLabel(Card):
    """Метка-пилюля (label из дизайн-системы)."""

    def __init__(self, text, accent=ORANGE, filled=False, font=13, **kw):
        super().__init__(fill=accent if filled else None,
                         outline=None if filled else accent,
                         radius=14, size_hint=(None, None), height=dp(28), **kw)
        self.lbl = Label(text=text, font_size=sp(font), bold=True, color=hexc("#FFFFFF"))
        self.add_widget(self.lbl)
        self.lbl.bind(texture_size=lambda i, s: setattr(self, "width", s[0] + dp(26)))

    def set_text(self, t):
        if self.lbl.text != t:
            self.lbl.text = t


class PillButton(Button):
    """kind: primary (заливка) / outline (контур) / grey."""

    def __init__(self, text, kind="outline", accent=ORANGE, **kw):
        kw.setdefault("size_hint_y", None)
        kw.setdefault("height", dp(52))
        super().__init__(text=text, background_normal="", background_down="",
                         background_color=(0, 0, 0, 0), bold=True, font_size=sp(16), **kw)
        self.kind = kind
        self.accent = accent
        with self.canvas.before:
            self._fc = Color()
            self._rect = RoundedRectangle(radius=[dp(26)])
            self._lc = Color()
            self._line = Line(width=dp(1.4))
        self.bind(pos=self._upd, size=self._upd, state=self._upd)
        self._upd()

    def set_kind(self, kind):
        self.kind = kind
        self._upd()

    def _upd(self, *a):
        down = self.state == "down"
        acc = hexc(self.accent)
        if self.kind == "primary":
            fill = [c * 0.8 for c in acc[:3]] + [1] if down else acc
            line = (0, 0, 0, 0)
        elif self.kind == "grey":
            fill = hexc("#767676" if down else GREY)
            line = (0, 0, 0, 0)
        else:
            fill = (acc[0], acc[1], acc[2], 0.28 if down else 0)
            line = acc
        self._fc.rgba = fill
        self._lc.rgba = line
        self._rect.pos = self.pos
        self._rect.size = self.size
        self._line.rounded_rectangle = (self.x, self.y, self.width, self.height, dp(26))


class Chip(Label):
    """Индикатор этапа: тёмный — выкл, оранжевый — активен."""

    def __init__(self, text, bg=INPUT, **kw):
        super().__init__(text=text, bold=True, font_size=sp(14), color=hexc(GREY),
                         size_hint_y=None, height=dp(40), **kw)
        self._bg = bg
        self.active = False
        with self.canvas.before:
            self._c = Color(*hexc(bg))
            self._r = RoundedRectangle(radius=[dp(20)])
        self.bind(pos=self._upd, size=self._upd)

    def _upd(self, *a):
        self._r.pos = self.pos
        self._r.size = self.size

    def set_active(self, a):
        a = bool(a)
        if a != self.active:
            self.active = a
            self._c.rgba = hexc(ORANGE if a else self._bg)
            self.color = hexc("#FFFFFF") if a else hexc(GREY)


class ProgressPill(Widget):
    def __init__(self, vmin, vmax, color, **kw):
        super().__init__(size_hint_y=None, height=dp(6), **kw)
        self.vmin, self.vmax, self.color, self.value = vmin, vmax, color, 0.0
        self.bind(pos=self.draw, size=self.draw)

    def _ratio(self, v):
        span = self.vmax - self.vmin
        return 0.0 if span == 0 else max(0.0, min(1.0, (v - self.vmin) / span))

    def set_value(self, v):
        self.value = v
        self.draw()

    def draw(self, *a):
        self.canvas.clear()
        with self.canvas:
            Color(*hexc(CARD))
            RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(3)])
            zero = self._ratio(0.0) if self.vmin < 0 < self.vmax else 0.0
            cur = self._ratio(self.value)
            lo, hi = min(zero, cur), max(zero, cur)
            w = self.width * (hi - lo)
            if w >= 1:
                Color(*hexc(self.color))
                RoundedRectangle(pos=(self.x + self.width * lo, self.y),
                                 size=(w, self.height), radius=[dp(3)])


class MetricCard(Card):
    shown = NumericProperty(0.0)

    def __init__(self, title, unit, vmin, vmax, color, **kw):
        super().__init__(fill=None, outline=ORANGE, radius=26, orientation="vertical",
                         padding=dp(18), spacing=dp(4), size_hint_y=None, height=dp(150), **kw)
        self.unit, self.vmin, self.vmax, self.color = unit, vmin, vmax, color

        top = BoxLayout(size_hint_y=None, height=dp(28))
        top.add_widget(PillLabel(title, accent=color))
        top.add_widget(Widget())
        rng = Label(text=f"{vmin:g} … {vmax:g} {unit}", font_size=sp(12),
                    color=hexc(GREY), size_hint=(None, 1), halign="right")
        rng.bind(texture_size=lambda i, s: setattr(i, "width", s[0]))
        top.add_widget(rng)
        self.add_widget(top)

        self.value_lbl = Label(markup=True, halign="left", valign="middle",
                               font_size=sp(46), bold=True, color=hexc(WHITE))
        _bind_text_size(self.value_lbl)
        self.add_widget(self.value_lbl)

        self.bar = ProgressPill(vmin, vmax, color)
        self.add_widget(self.bar)
        self.bind(shown=self._on_shown)
        self._on_shown(self, 0.0)

    def set_target(self, t):
        t = max(self.vmin, min(self.vmax, t))
        Animation.cancel_all(self, "shown")
        Animation(shown=t, d=0.35, t="out_cubic").start(self)

    def _on_shown(self, inst, v):
        col = self.color.lstrip("#") + "ff"
        self.value_lbl.text = f"{v:.1f} [size={int(sp(20))}][color={col}]{self.unit}[/color][/size]"
        self.bar.set_value(v)


class GraphView(Widget):
    MAXPTS = 200

    def __init__(self, color, **kw):
        super().__init__(**kw)
        self.color = color
        self.data = deque(maxlen=self.MAXPTS)
        self.mn, self.mx = 0.0, 100.0
        self.bind(pos=self.redraw, size=self.redraw)

    def add(self, v):
        self.data.append(v)
        if len(self.data) >= 3:
            recent = list(self.data)[-100:]
            lo, hi = min(recent), max(recent)
            m = max((hi - lo) * 0.15, 0.5)
            self.mn, self.mx = lo - m, hi + m
        self.redraw()

    def redraw(self, *a):
        self.canvas.clear()
        with self.canvas:
            Color(*hexc(GRID))
            for i in range(4):
                y = self.y + self.height * i / 3
                Line(points=[self.x, y, self.right, y], width=1,
                     dash_length=dp(2), dash_offset=dp(3))
            if len(self.data) < 2:
                return
            rng = (self.mx - self.mn) or 1
            pts = []
            for i, v in enumerate(self.data):
                x = self.x + i * self.width / (self.MAXPTS - 1)
                y = self.y + max(0.0, min(1.0, (v - self.mn) / rng)) * self.height
                pts += [x, y]
            Color(*hexc(self.color))
            Line(points=pts, width=dp(1.8), joint="round", cap="round")
            Ellipse(pos=(pts[-2] - dp(4), pts[-1] - dp(4)), size=(dp(8), dp(8)))


class GraphCard(Card):
    def __init__(self, title, color, **kw):
        super().__init__(fill=CARD, radius=24, orientation="vertical", padding=dp(16),
                         spacing=dp(6), size_hint_y=None, height=dp(170), **kw)
        head = BoxLayout(size_hint_y=None, height=dp(30))
        col = color.lstrip("#") + "ff"
        t = Label(text=f"[color={col}]●[/color]  {title}", markup=True, bold=True,
                  font_size=sp(14), color=hexc(TEXT2), halign="left", valign="middle")
        _bind_text_size(t)
        self.value = Label(text="0.00", bold=True, font_size=sp(22), color=hexc(WHITE),
                           halign="right", valign="middle", size_hint_x=0.5)
        _bind_text_size(self.value)
        head.add_widget(t)
        head.add_widget(self.value)
        self.add_widget(head)
        self.view = GraphView(color)
        self.add_widget(self.view)

    def add_point(self, v):
        self.view.add(v)
        self.value.text = f"{v:.2f}"


def title_label(text, size=20):
    lbl = Label(text=text, bold=True, font_size=sp(size), color=hexc(WHITE),
                halign="left", valign="middle", size_hint_y=None, height=dp(size * 1.7))
    _bind_text_size(lbl)
    return lbl


def caption(text, size=12, color=GREY, height=None):
    lbl = Label(text=text, font_size=sp(size), color=hexc(color), halign="left",
                valign="middle", size_hint_y=None, height=height or dp(size * 1.8))
    _bind_text_size(lbl)
    return lbl


# ==================== ПРИЛОЖЕНИЕ ====================
class TelemetryApp(App):
    title = "Телеметрия ракеты"

    def build(self):
        self.t = {
            "Time_ms": 0, "Altitude_cm": 0, "Ax_mg": 0, "Ay_mg": 0, "Az_mg": 0,
            "Start_flag": 0, "Apogee_flag": 0, "Parachute_flag": 0, "MGM_flag": 0,
            "Landing_flag": 0, "GPS_lat": 0.0, "GPS_lon": 0.0, "GPS_data_valid": 0,
            "NS": "N", "WE": "E", "TeamID": TEAM_ID,
        }
        self.receiver = None
        self.connected = False
        self._prev_alt = 0.0
        self._prev_time = time.time()
        self._log = deque(maxlen=12)
        self._log_dirty = True
        self._chute_armed_until = 0.0
        self._gps_shown = None

        self._init_file()

        root = ScrollView(do_scroll_x=False, bar_width=0)
        col = BoxLayout(orientation="vertical", size_hint_y=None, padding=[dp(16), dp(18)],
                        spacing=dp(14))
        col.bind(minimum_height=col.setter("height"))
        root.add_widget(col)

        # --- шапка ---
        col.add_widget(title_label("Телеметрия", 32))
        col.add_widget(caption(f"Ракета  ·  USB  ·  {BAUD_RATE} бод", 13, GREY))
        chips = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(8))
        self.chip_link = Chip("Связь", bg=CARD)
        self.chip_rec = Chip("Запись", bg=CARD)
        self.chip_rec.set_active(True)
        self.team_pill = PillLabel(f"Команда {TEAM_ID}", filled=True, font=14)
        self.team_pill.height = dp(40)
        chips.add_widget(self.chip_link)
        chips.add_widget(self.chip_rec)
        chips.add_widget(self.team_pill)
        col.add_widget(chips)

        # --- подключение ---
        conn = Card(orientation="vertical", padding=dp(18), spacing=dp(10),
                    size_hint_y=None, height=dp(160))
        conn.add_widget(title_label("Подключение", 18))
        self.status_lbl = caption("Не подключено", 13, GREY)
        conn.add_widget(self.status_lbl)
        self.connect_btn = PillButton("Подключить", "primary")
        self.connect_btn.bind(on_release=lambda *_: self.toggle_connection())
        conn.add_widget(self.connect_btn)
        col.add_widget(conn)

        # --- показания ---
        self.m_alt = MetricCard("ВЫСОТА", "м", 0, 500, C_ALT)
        self.m_spd = MetricCard("СКОРОСТЬ", "м/с", -20, 60, C_SPEED)
        self.m_acc = MetricCard("УСКОРЕНИЕ Z", "g", -16, 16, C_AZ)
        for m in (self.m_alt, self.m_spd, self.m_acc):
            col.add_widget(m)

        # --- этапы, время, GPS ---
        fc = Card(orientation="vertical", padding=dp(18), spacing=dp(12),
                  size_hint_y=None, height=dp(250))
        fc.add_widget(title_label("Этапы полёта", 18))
        grid = GridLayout(cols=3, spacing=dp(8), size_hint_y=None, height=dp(88),
                          row_default_height=dp(40), row_force_default=True)
        self.f_start = Chip("Старт")
        self.f_apogee = Chip("Апогей")
        self.f_chute = Chip("Парашют")
        self.f_mgm = Chip("MGM")
        self.f_land = Chip("Посадка")
        for c in (self.f_start, self.f_apogee, self.f_chute, self.f_mgm, self.f_land):
            grid.add_widget(c)
        fc.add_widget(grid)
        info = BoxLayout(spacing=dp(10))
        left = BoxLayout(orientation="vertical")
        self.time_lbl = Label(text="00:00.0", bold=True, font_size=sp(30), halign="left",
                              valign="middle", color=hexc(WHITE))
        _bind_text_size(self.time_lbl)
        left.add_widget(self.time_lbl)
        left.add_widget(caption("Время полёта", 12))
        right = BoxLayout(orientation="vertical")
        self.gps_lbl = Label(text="—", bold=True, font_size=sp(15), halign="right",
                             valign="middle", color=hexc(WHITE))
        _bind_text_size(self.gps_lbl)
        right.add_widget(self.gps_lbl)
        self.gps_state = caption("GPS: нет сигнала", 12)
        self.gps_state.halign = "right"
        right.add_widget(self.gps_state)
        info.add_widget(left)
        info.add_widget(right)
        fc.add_widget(info)
        col.add_widget(fc)

        # --- графики ---
        self.g_alt = GraphCard("Высота, м", C_ALT)
        self.g_spd = GraphCard("Скорость, м/с", C_SPEED)
        self.g_ax = GraphCard("Ускорение X, g", C_AX)
        self.g_ay = GraphCard("Ускорение Y, g", C_AY)
        self.g_az = GraphCard("Ускорение Z, g", C_AZ)
        for g in (self.g_alt, self.g_spd, self.g_ax, self.g_ay, self.g_az):
            col.add_widget(g)

        # --- команды ---
        cmd = Card(orientation="vertical", padding=dp(18), spacing=dp(10),
                   size_hint_y=None, height=dp(300))
        cmd.add_widget(title_label("Команды", 18))
        cg = GridLayout(cols=2, spacing=dp(10), row_default_height=dp(52), row_force_default=True)
        b_pre = PillButton("Предстарт", "primary")
        b_imu = PillButton("Сброс IMU")
        b_buz = PillButton("Зуммер")
        self.b_chute = PillButton("Парашют", accent=DANGER)
        b_pre.bind(on_release=lambda *_: self.send_cmd("S0000", "Предстарт"))
        b_imu.bind(on_release=lambda *_: self.send_cmd("H0000", "Сброс IMU"))
        b_buz.bind(on_release=lambda *_: self.send_cmd("B0000", "Зуммер"))
        self.b_chute.bind(on_release=lambda *_: self.on_chute())
        for b in (b_pre, b_imu, b_buz, self.b_chute):
            cg.add_widget(b)
        cmd.add_widget(cg)
        cmd.add_widget(caption("Парашют: нажмите дважды в течение 3 секунд", 12))
        col.add_widget(cmd)

        # --- журнал ---
        logc = Card(orientation="vertical", padding=dp(18), spacing=dp(6),
                    size_hint_y=None, height=dp(260))
        logc.add_widget(title_label("Журнал", 18))
        self.log_lbl = Label(text="", font_size=sp(11), color=hexc(TEXT2), halign="left",
                             valign="top")
        _bind_text_size(self.log_lbl)
        logc.add_widget(self.log_lbl)
        col.add_widget(logc)

        Clock.schedule_interval(self.tick, 0.1)
        self._keep_screen_on()
        self.log("Приложение запущено")
        return root

    # ---------- служебное ----------
    def _keep_screen_on(self):
        if platform != "android":
            return
        try:
            from android.runnable import run_on_ui_thread
            from jnius import autoclass

            @run_on_ui_thread
            def _flag():
                act = autoclass("org.kivy.android.PythonActivity").mActivity
                act.getWindow().addFlags(128)  # FLAG_KEEP_SCREEN_ON
            _flag()
        except Exception:
            pass

    def log(self, msg):
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self._log.append(f"[{ts}] {msg}")
        self._log_dirty = True

    def _init_file(self):
        d = data_dir()
        os.makedirs(d, exist_ok=True)
        n = datetime.datetime.now()
        self.file_path = os.path.join(
            d, f"fly_data_{n.year}-{n.month}-{n.day}_{n.hour}-{n.minute}-{n.second}.csv")
        with open(self.file_path, "w", encoding="utf-8") as f:
            f.write(self.file_path + "\n")
            f.write("TeamID;Time[ms];Altitude[cm];Ax[mg];Ay[mg];Az[mg];"
                    "Start flag;Apogee flag;Parachute flag;MGM flag;Landing flag;"
                    "GPS lat;NS;GPS lon;WE;GPS Data Valid\n")

    # ---------- подключение ----------
    def toggle_connection(self):
        if self.connected:
            self.disconnect()
        else:
            self.connect()

    def connect(self):
        try:
            ser = open_port(BAUD_RATE)
        except UsbPermissionPending:
            self.status_lbl.text = "Разрешите доступ к USB и нажмите «Подключить» ещё раз"
            self.log("Запрошено разрешение на USB")
            return
        except Exception as e:
            self.status_lbl.text = f"Ошибка: {e}"
            self.log(f"Ошибка подключения: {e}")
            return
        self.receiver = Receiver(ser, self._on_frame, self._on_text, self.log)
        self.receiver.start()
        self.connected = True
        self.connect_btn.text = "Отключить"
        self.connect_btn.set_kind("grey")
        self.status_lbl.text = "Подключено"
        self.chip_link.set_active(True)
        self.log("Подключено")

    def disconnect(self):
        if self.receiver:
            self.receiver.stop()
            self.receiver = None
        self.connected = False
        self.connect_btn.text = "Подключить"
        self.connect_btn.set_kind("primary")
        self.status_lbl.text = "Не подключено"
        self.chip_link.set_active(False)
        self.log("Отключено")

    def on_stop(self):
        if self.receiver:
            self.receiver.stop()

    # ---------- приём (вызывается из потока) ----------
    def _on_frame(self, fr):
        self.t = fr
        t = fr
        line = (f"{t['TeamID']};{t['Time_ms']};{t['Altitude_cm']};{t['Ax_mg']};{t['Ay_mg']};"
                f"{t['Az_mg']};{t['Start_flag']};{t['Apogee_flag']};{t['Parachute_flag']};"
                f"{t['MGM_flag']};{t['Landing_flag']};{t['GPS_lat']};{t['NS']};"
                f"{t['GPS_lon']};{t['WE']};{t['GPS_data_valid']}\n")
        try:
            with open(self.file_path, "a", encoding="utf-8") as f:
                f.write(line)
        except Exception as e:
            self.log(f"Ошибка записи файла: {e}")

    def _on_text(self, text):
        self.log(f"Текст: {text}")

    # ---------- команды ----------
    def send_cmd(self, cmd, name):
        if not self.connected or not self.receiver:
            self.log("Нет подключения — команда проигнорирована")
            return
        if self.receiver.send(cmd):
            self.log(f"{name}: команда поставлена в очередь")

    def on_chute(self):
        now = time.time()
        if now < self._chute_armed_until:
            self._chute_armed_until = 0.0
            self.b_chute.text = "Парашют"
            self.send_cmd("P0000", "Парашют")
        else:
            self._chute_armed_until = now + 3.0
            self.b_chute.text = "Нажмите ещё раз"

    # ---------- обновление интерфейса ----------
    def tick(self, dt):
        t = self.t
        now = time.time()
        d = now - self._prev_time
        alt_m = t["Altitude_cm"] / 100.0
        speed = (alt_m - self._prev_alt) / d if d > 0 else 0.0
        if abs(speed) < 0.05:
            speed = 0.0
        self._prev_alt, self._prev_time = alt_m, now

        self.m_alt.set_target(alt_m)
        self.m_spd.set_target(speed)
        self.m_acc.set_target(t["Az_mg"] / 1000.0)

        self.g_alt.add_point(alt_m)
        self.g_spd.add_point(speed)
        self.g_ax.add_point(t["Ax_mg"] / 1000.0)
        self.g_ay.add_point(t["Ay_mg"] / 1000.0)
        self.g_az.add_point(t["Az_mg"] / 1000.0)

        self.f_start.set_active(t["Start_flag"])
        self.f_apogee.set_active(t["Apogee_flag"])
        self.f_chute.set_active(t["Parachute_flag"])
        self.f_mgm.set_active(t["MGM_flag"])
        self.f_land.set_active(t["Landing_flag"])

        self.team_pill.set_text(f"Команда {t['TeamID']}")

        total = t["Time_ms"] / 1000.0
        self.time_lbl.text = f"{int(total // 60):02d}:{total % 60:04.1f}"
        valid = bool(t["GPS_data_valid"])
        self.gps_lbl.text = (f"{t['GPS_lat']:.4f}° {t['NS']}  {t['GPS_lon']:.4f}° {t['WE']}"
                             if valid else "—")
        if valid != self._gps_shown:
            self._gps_shown = valid
            self.gps_state.text = "GPS: есть фиксация" if valid else "GPS: нет сигнала"
            self.gps_state.color = hexc(ORANGE if valid else GREY)

        if self.b_chute.text != "Парашют" and now > self._chute_armed_until:
            self.b_chute.text = "Парашют"

        if self._log_dirty:
            self._log_dirty = False
            self.log_lbl.text = "\n".join(self._log)


if __name__ == "__main__":
    Window.size = (dp(400), dp(820)) if platform not in ("android", "ios") else Window.size
    TelemetryApp().run()
