"""
데스크톱 펫 — 몽글이(구름) & 볼트(로봇)

설치:  pip install PySide6
실행:  python desktop_pet.py cloud         # 몽글이
       python desktop_pet.py robot         # 볼트
       python desktop_pet.py cloud robot   # 둘 다 같이

내 이미지로:
       python desktop_pet.py --image my_pet.png            # 배경 투명한 PNG
       python desktop_pet.py --image my_pet.jpg --key      # 흰 배경 등 자동 제거
       python desktop_pet.py --image dance.gif             # GIF면 그대로 움직임
       python desktop_pet.py --image my_pet_folder         # 상태별 프레임 폴더
       옵션: --size 150 (크기)  --facing right|left (걸을 때 좌우 반전)

  폴더 방식은 파일 이름 앞부분으로 상태를 구분해요:
       idle_1.png, idle_2.png   가만히 있을 때
       walk_1.png, walk_2.png   걸을 때
       sleep.png                잘 때 (똑바로 그려두면 프로그램이 기울여요)
       held.png                 들었을 때/떨어질 때/콕 찔렀을 때 (없으면 기본 표정)
       blink.png                가끔 눈 깜빡일 때
       happy.png                쓰다듬거나 밥 줬을 때
       hungry.png               배고플 때
  없는 상태는 idle 그림을 써요. walk 그림이 없으면 좌우로 뒤뚱거리며 걸어요.

조작:  왼쪽 드래그 = 집어서 던지기
       클릭        = 콕 찌르기 (놀라서 폴짝)
       더블클릭    = 쓰다듬기
       우클릭      = 메뉴 (밥/충전, 쓰다듬기, 재우기, 상태 보기, 종료)

상태(배부름·기운·애정)는 ~/.desktop_pet/<캐릭터>.json 에 저장돼서
껐다 켜도 이어서 키울 수 있어요.
"""
import sys
import json
import math
import random
import argparse
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QPointF, QRectF, QRect
from PySide6.QtGui import QPainter, QColor, QPainterPath, QPen, QFont, QImage, QImageReader
from PySide6.QtWidgets import QApplication, QWidget, QMenu

W, H = 150, 170            # 창 크기 (위쪽은 말풍선 자리)
CX, CY = W / 2, 120        # 캐릭터 중심
SAVE_DIR = Path.home() / ".desktop_pet"
PETS = []

CHARS = {
    "cloud": {"name": "몽글이", "food": "밥 주기", "hungry": "배고파…",
              "fed": "냠냠!", "sleepy": "졸려…", "wake": "잘 잤다!",
              "poke": ["앗!", "간지러워~", "왜~?"]},
    "robot": {"name": "볼트", "food": "충전하기", "hungry": "배터리 부족…",
              "fed": "충전 완료!", "sleepy": "절전 모드…", "wake": "시스템 가동!",
              "poke": ["삐빅!", "충격 감지!", "왜요?"]},
}
CUSTOM_INFO = {"food": "밥 주기", "hungry": "배고파…", "fed": "냠냠!",
               "sleepy": "졸려…", "wake": "잘 잤다!", "poke": ["선좀넘지마", "왜~?", "내가 왜 영띤놈이지?"]}

# ---------- 내 이미지 불러오기 ----------
IMG_EXT = {".png", ".gif", ".webp", ".jpg", ".jpeg", ".bmp"}
STATES = ("idle", "walk", "sleep", "held", "blink", "happy", "hungry")


def read_frames(path):
    """이미지 파일 하나에서 프레임 읽기 (GIF·WebP 애니메이션이면 모든 프레임)"""
    reader = QImageReader(str(path))
    frames = []
    while len(frames) < 300:
        img = reader.read()
        if img.isNull():
            break
        frames.append(img.convertToFormat(QImage.Format_ARGB32))
        if not reader.supportsAnimation():
            break
    return frames


def remove_background(img, tol=60):
    """네 모서리와 이어진 배경색만 투명하게 (캐릭터 안쪽 흰색은 유지)"""
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    buf = bytearray(bytes(img.constBits())[: bpl * h])
    corners = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    refs = []
    for x, y in corners:
        i = y * bpl + x * 4
        if buf[i + 3] > 0:
            refs.append((buf[i], buf[i + 1], buf[i + 2]))
    if not refs:
        return img                                     # 이미 배경이 투명함
    seen = bytearray(w * h)
    stack = list(corners)
    while stack:
        x, y = stack.pop()
        k = y * w + x
        if seen[k]:
            continue
        seen[k] = 1
        i = y * bpl + x * 4
        b, g, r, a = buf[i], buf[i + 1], buf[i + 2], buf[i + 3]
        if a and not any(abs(b - rb) + abs(g - rg) + abs(r - rr) <= tol for rb, rg, rr in refs):
            continue
        buf[i:i + 4] = b"\x00\x00\x00\x00"
        if x > 0:
            stack.append((x - 1, y))
        if x < w - 1:
            stack.append((x + 1, y))
        if y > 0:
            stack.append((x, y - 1))
        if y < h - 1:
            stack.append((x, y + 1))
    return QImage(bytes(buf), w, h, bpl, QImage.Format_ARGB32).copy()


def alpha_bbox(img):
    """투명하지 않은 부분의 영역"""
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    data = bytes(img.constBits())[: bpl * h]
    table = bytes(0 if v <= 10 else 1 for v in range(256))
    top = bottom = None
    left, right = w, -1
    for y in range(h):
        row = data[y * bpl + 3: y * bpl + 4 * w: 4].translate(table)
        first = row.find(1)
        if first < 0:
            continue
        if top is None:
            top = y
        bottom = y
        left, right = min(left, first), max(right, row.rfind(1))
    if top is None:
        return None
    return QRect(left, top, right - left + 1, bottom - top + 1)


def load_sprite(path, size, dpr, key_bg):
    """파일 하나 또는 폴더 → {상태: [프레임, ...]}"""
    p = Path(path).expanduser()
    if p.is_dir():
        files = sorted(f for f in p.iterdir() if f.suffix.lower() in IMG_EXT)
        sets = {st: [fr for f in files if f.stem.lower().startswith(st) for fr in read_frames(f)]
                for st in STATES}
        sets = {k: v for k, v in sets.items() if v}
        if not sets:
            sets = {"idle": [fr for f in files for fr in read_frames(f)]}
    elif p.is_file():
        sets = {"idle": read_frames(p)}
    else:
        raise SystemExit(f"이미지를 찾을 수 없어요: {p}")
    if not any(sets.values()):
        raise SystemExit(f"읽을 수 있는 이미지가 없어요: {p}")
    if "idle" not in sets:
        sets["idle"] = list(sets.get("walk") or next(iter(sets.values())))

    target = size * dpr
    for st, frames in sets.items():
        out = []
        for img in frames:
            if max(img.width(), img.height()) > target * 2:          # 큰 이미지는 미리 축소
                img = img.scaled(int(target * 2), int(target * 2),
                                 Qt.KeepAspectRatio, Qt.SmoothTransformation)
            if key_bg:
                img = remove_background(img)
            out.append(img)
        boxes = [b for b in (alpha_bbox(i) for i in out) if b]       # 공통 여백 잘라내기
        if boxes:
            box = boxes[0]
            for b in boxes[1:]:
                box = box.united(b)
            out = [i.copy(box) for i in out]
        sets[st] = out

    biggest = max(max(i.width(), i.height()) for fr in sets.values() for i in fr)
    factor = target / biggest
    mode = Qt.FastTransformation if factor >= 2 else Qt.SmoothTransformation  # 도트는 선명하게
    for st, frames in sets.items():
        scaled = []
        for img in frames:
            s = img.scaled(max(1, round(img.width() * factor)), max(1, round(img.height() * factor)),
                           Qt.IgnoreAspectRatio, mode)
            s.setDevicePixelRatio(dpr)
            scaled.append(s)
        sets[st] = scaled
    return sets


class Pet(QWidget):
    def __init__(self, kind, sprite=None, name=None, facing="front"):
        super().__init__()
        self.kind = kind
        self.sprite = sprite
        self.facing = facing
        if sprite:
            self.info = dict(CUSTOM_INFO, name=name)
            self.save_path = SAVE_DIR / f"img_{name}.json"
            tallest = max(i.height() / i.devicePixelRatio() for fr in sprite.values() for i in fr)
            self.top_y = CY + 40 - tallest
        else:
            self.info = CHARS[kind]
            self.save_path = SAVE_DIR / f"{kind}.json"
            self.top_y = CY - 60
        self.setWindowTitle(self.info["name"])
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.resize(W, H)

        self.area = QApplication.primaryScreen().availableGeometry()
        self.floor = self.area.bottom() - H + 1
        self.px = float(random.randint(self.area.left(), self.area.right() - W))
        self.py = float(self.area.top())       # 화면 위에서 떨어지며 등장
        self.vx = self.vy = 0.0
        self.dir = random.choice([-1, 1])
        self.state, self.state_ticks = "fall", 0
        self.frame = 0
        self.squash = 0.0
        self.dragging = False
        self.drag_offset = QPointF()
        self.mouse_hist = []
        self.bubble, self.bubble_ticks = "", 0
        self.heart_ticks = 0
        self.poke_ticks = 0

        self.stats = {"hunger": 80.0, "energy": 80.0, "love": 0.0}
        self.load()

        self.tick_timer = QTimer(self)
        self.tick_timer.timeout.connect(self.tick)
        self.tick_timer.start(33)              # 약 30fps
        self.stat_timer = QTimer(self)
        self.stat_timer.timeout.connect(self.update_stats)
        self.stat_timer.start(5000)            # 5초마다 수치 변화

        self.move(int(self.px), int(self.py))
        self.show()

    # ---------- 저장 ----------
    def load(self):
        try:
            self.stats.update(json.loads(self.save_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    def save(self):
        SAVE_DIR.mkdir(exist_ok=True)
        self.save_path.write_text(json.dumps(self.stats), encoding="utf-8")

    # ---------- 상태 ----------
    def say(self, text, secs=2.5):
        self.bubble, self.bubble_ticks = text, int(secs * 30)

    def set_state(self, s):
        dur = {"walk": (3, 8), "idle": (2, 6), "sleep": (15, 30)}.get(s, (3, 3))
        self.state = s
        self.state_ticks = int(30 * random.uniform(*dur))

    def choose_state(self):
        e = self.stats["energy"]
        if e < 20:
            if self.state != "sleep":
                self.say(self.info["sleepy"])
            self.set_state("sleep")
            return
        if self.state == "sleep":
            self.say(self.info["wake"])
        r = random.random()
        if r < 0.45:
            self.set_state("walk")
            self.dir = random.choice([-1, 1])
        elif r < 0.9 or e > 70:
            self.set_state("idle")
        else:
            self.set_state("sleep")

    def update_stats(self):
        s = self.stats
        s["hunger"] = max(0.0, s["hunger"] - 1.0)
        if self.state == "sleep":
            s["energy"] = min(100.0, s["energy"] + 4)
        else:
            s["energy"] = max(0.0, s["energy"] - 0.7)
        if s["hunger"] < 30 and random.random() < 0.3:
            self.say(self.info["hungry"])
        self.save()

    # ---------- 행동 ----------
    def feed(self):
        self.stats["hunger"] = min(100.0, self.stats["hunger"] + 25)
        self.heart_ticks = 30
        self.say(self.info["fed"])
        self.save()

    def pet(self):
        self.stats["love"] += 1
        self.heart_ticks = 45
        self.poke_ticks = 0
        if self.state == "sleep":
            self.set_state("idle")
        self.say(random.choice(["헤헤", "좋아!", "♥"]))
        self.save()

    def toggle_sleep(self):
        if self.state == "sleep":
            self.set_state("idle")
            self.say(self.info["wake"])
        else:
            self.set_state("sleep")
            self.say(self.info["sleepy"])

    def show_status(self):
        s = self.stats
        self.say(f"배 {s['hunger']:.0f}  기운 {s['energy']:.0f}\n애정 {s['love']:.0f}", 4)

    def quit_pet(self):
        self.save()
        self.close()
        if self in PETS:
            PETS.remove(self)
        if not PETS:
            QApplication.quit()

    # ---------- 물리 + 애니메이션 ----------
    def tick(self):
        self.frame += 1
        self.bubble_ticks = max(0, self.bubble_ticks - 1)
        self.heart_ticks = max(0, self.heart_ticks - 1)
        self.poke_ticks = max(0, self.poke_ticks - 1)
        self.squash *= 0.8
        left, right = self.area.left(), self.area.right() - W + 1

        if not self.dragging:
            if self.state == "fall":
                self.vy += 1.1                          # 중력
                self.px += self.vx
                self.py += self.vy
                if self.px < left or self.px > right:   # 벽에 튕김
                    self.px = min(max(self.px, left), right)
                    self.vx = -self.vx * 0.6
                if self.py < self.area.top():
                    self.py = self.area.top()
                    self.vy = max(self.vy, 0.0)
                if self.py >= self.floor:               # 바닥 착지
                    self.py = self.floor
                    if self.vy > 10:
                        self.squash = min(self.vy / 40, 0.25)
                        self.vy = -self.vy * 0.35
                        self.vx *= 0.6
                    else:
                        self.vx = self.vy = 0.0
                        self.squash = 0.15
                        self.set_state("idle")
            else:
                if self.state == "walk":
                    self.px += self.dir * 1.6
                    if self.px <= left or self.px >= right:
                        self.px = min(max(self.px, left), right)
                        self.dir *= -1
                self.state_ticks -= 1
                if self.state_ticks <= 0:
                    self.choose_state()
            self.move(int(self.px), int(self.py))
        self.update()

    # ---------- 마우스 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.dragging = True
            self.drag_offset = e.globalPosition() - QPointF(self.px, self.py)
            self.mouse_hist = [e.globalPosition()]
            self.press_pos = e.globalPosition()
            self.prev_state = self.state
            self.state = "held"

    def mouseMoveEvent(self, e):
        if self.dragging:
            p = e.globalPosition() - self.drag_offset
            self.px, self.py = p.x(), p.y()
            self.move(int(self.px), int(self.py))
            self.mouse_hist = (self.mouse_hist + [e.globalPosition()])[-5:]

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.dragging:
            self.dragging = False
            if len(self.mouse_hist) >= 2:               # 던진 속도 계산
                d = self.mouse_hist[-1] - self.mouse_hist[0]
                n = len(self.mouse_hist) - 1
                self.vx = max(-30.0, min(30.0, d.x() / n))
                self.vy = max(-30.0, min(30.0, d.y() / n))
            else:
                self.vx = self.vy = 0.0
            self.state = "fall"
            moved = e.globalPosition() - self.press_pos
            if abs(moved.x()) + abs(moved.y()) < 4:     # 드래그 없이 클릭 = 콕 찌르기
                self.poke()

    def poke(self):
        self.poke_ticks = 25
        self.vx, self.vy = 0.0, -7.0                   # 깜짝 놀라서 폴짝
        if self.prev_state == "sleep":
            self.say(self.info["wake"])
        else:
            self.say(random.choice(self.info["poke"]), 1.5)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.pet()

    def contextMenuEvent(self, e):
        m = QMenu(self)
        items = [
            (self.info["food"], self.feed),
            ("쓰다듬기", self.pet),
            ("깨우기" if self.state == "sleep" else "재우기", self.toggle_sleep),
            ("상태 보기", self.show_status),
            (None, None),
            ("종료", self.quit_pet),
        ]
        for text, fn in items:
            if text is None:
                m.addSeparator()
            else:
                m.addAction(text).triggered.connect(fn)
        m.exec(e.globalPos())

    # ---------- 그리기 ----------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        if self.state != "held" and self.py >= self.floor - 2:   # 그림자
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 40))
            p.drawEllipse(QPointF(CX, H - 8), 36, 5)

        bob = 0.0
        if self.state == "walk":
            bob = -abs(math.sin(self.frame * 0.35)) * 4
        elif self.state == "idle":
            bob = math.sin(self.frame * 0.12) * 2
        elif self.state == "sleep":
            bob = math.sin(self.frame * 0.06) * 1.5

        p.save()
        p.translate(CX, CY + 40 + bob)                    # 발밑 기준으로 찌그러지게
        if self.sprite and self.facing == "front":
            sx = 1                                         # 정면 그림은 뒤집지 않음
        else:
            sx = self.dir * (-1 if self.facing == "left" else 1)
        p.scale(sx * (1 + self.squash), 1 - self.squash)
        p.translate(0, -40)
        if self.sprite:
            self.draw_sprite(p)
        elif self.kind == "cloud":
            self.draw_cloud(p)
        else:
            self.draw_robot(p)
        p.restore()

        self.draw_overlay(p)
        self.draw_bubble(p)
        p.end()

    def draw_sprite(self, p):
        sp = self.sprite
        mode = self.eye_mode()
        wants = {"sleep": ["sleep", "blink"], "happy": ["happy"],
                 "surprised": ["held"], "blink": ["blink"]}.get(mode, [])
        if mode == "open" and self.stats["hunger"] < 30 and self.state != "walk":
            wants = ["hungry"]
        if self.state == "walk":
            wants.append("walk")
        key = next((k for k in wants if k in sp), "idle")
        frames = sp[key]
        speed = 4 if key == "walk" else 7
        img = frames[(self.frame // speed) % len(frames)]

        angle = 0.0
        if self.state == "walk" and "walk" not in sp:     # 걷기 그림이 없으면 뒤뚱뒤뚱
            angle = math.sin(self.frame * 0.35) * 6
        elif self.state == "sleep":                       # 잘 때는 고개를 기울임
            angle = 10 + math.sin(self.frame * 0.06) * 2
        p.translate(0, 40)
        p.rotate(angle)
        p.translate(0, -40)

        dpr = img.devicePixelRatio()
        w, h = img.width() / dpr, img.height() / dpr
        p.drawImage(QRectF(-w / 2, 40 - h, w, h), img)

    def eye_mode(self):
        if self.state == "sleep":
            return "sleep"
        if self.heart_ticks > 0:
            return "happy"
        if self.state in ("held", "fall") or self.poke_ticks > 0:
            return "surprised"
        if self.frame % 100 < 4:
            return "blink"
        return "open"

    def draw_cloud(self, p):
        path = QPainterPath()
        path.setFillRule(Qt.WindingFill)
        for x, y, r in [(-28, 8, 26), (0, -6, 32), (28, 8, 26), (-12, 18, 24), (14, 18, 24)]:
            path.addEllipse(QPointF(x, y), r, r)
        p.setPen(QPen(QColor("#9cc3e6"), 3))
        p.setBrush(QColor("#ffffff"))
        p.drawPath(path.simplified())

        p.setPen(Qt.NoPen)                                 # 볼터치
        p.setBrush(QColor(255, 150, 170, 110))
        p.drawEllipse(QPointF(-22, 16), 8, 5)
        p.drawEllipse(QPointF(32, 16), 8, 5)

        ink = QColor("#3a4a5c")
        mode = self.eye_mode()
        for ex in (-10, 18):
            self.draw_eye(p, ex, 4, mode, ink)

        pen = QPen(ink, 2.5)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        if mode == "surprised":
            p.drawEllipse(QPointF(4, 18), 3, 4)
        elif self.stats["hunger"] < 30:
            p.drawArc(QRectF(-1, 16, 10, 8), 0, 180 * 16)        # 시무룩
        else:
            p.drawArc(QRectF(-1, 10, 10, 8), 180 * 16, 180 * 16)  # 웃음

        if self.stats["hunger"] < 30 and self.state != "sleep":    # 눈물방울
            drop = QPainterPath()
            y = -2 + (self.frame % 40) * 0.4
            drop.moveTo(-34, y)
            drop.quadTo(-28, y + 10, -34, y + 12)
            drop.quadTo(-40, y + 10, -34, y)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#7cc4ff"))
            p.drawPath(drop)

    def draw_robot(self, p):
        walking = self.state == "walk"
        lift = math.sin(self.frame * 0.35) * 4 if walking else 0.0

        p.setPen(Qt.NoPen)                                 # 다리
        p.setBrush(QColor("#546e7a"))
        p.drawRoundedRect(QRectF(-18, 26 - max(lift, 0), 10, 14), 3, 3)
        p.drawRoundedRect(QRectF(8, 26 - max(-lift, 0), 10, 14), 3, 3)

        p.setPen(QPen(QColor("#78909c"), 2))               # 몸통
        p.setBrush(QColor("#b0bec5"))
        p.drawRoundedRect(QRectF(-24, 2, 48, 28), 8, 8)

        level = self.stats["hunger"] / 100                 # 가슴 배터리 표시
        p.setPen(QPen(QColor("#37474f"), 1.5))
        p.setBrush(QColor("#eceff1"))
        p.drawRoundedRect(QRectF(-12, 10, 24, 10), 2, 2)
        p.setPen(Qt.NoPen)
        p.setBrush(self.battery_color())
        p.drawRect(QRectF(-10, 12, 20 * level, 6))

        p.setPen(QPen(QColor("#78909c"), 2.5))             # 안테나
        p.drawLine(QPointF(0, -40), QPointF(0, -56))
        bulb = self.battery_color()
        if self.state == "sleep" or (level < 0.3 and self.frame % 30 < 15):
            bulb = bulb.darker(250)
        p.setPen(Qt.NoPen)
        p.setBrush(bulb)
        p.drawEllipse(QPointF(0, -60), 5, 5)

        p.setPen(QPen(QColor("#90a4ae"), 2))               # 머리
        p.setBrush(QColor("#dfe6ea"))
        p.drawRoundedRect(QRectF(-36, -40, 72, 46), 16, 16)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#263238"))                      # 화면(바이저)
        p.drawRoundedRect(QRectF(-28, -32, 56, 30), 10, 10)

        glow = QColor("#4dd0e1") if self.state != "sleep" else QColor("#2e5f66")
        mode = self.eye_mode()
        for ex in (-11, 14):
            self.draw_eye(p, ex, -17, mode, glow, robot=True)

    def battery_color(self):
        h = self.stats["hunger"]
        if h > 60:
            return QColor("#66bb6a")
        if h > 30:
            return QColor("#ffca28")
        return QColor("#ef5350")

    def draw_eye(self, p, x, y, mode, color, robot=False):
        pen = QPen(color, 2.5)
        pen.setCapStyle(Qt.RoundCap)
        if mode in ("sleep", "blink"):
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            if mode == "sleep":
                p.drawArc(QRectF(x - 5, y - 5, 10, 10), 180 * 16, 180 * 16)
            else:
                p.drawLine(QPointF(x - 5, y), QPointF(x + 5, y))
        elif mode == "happy":
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(x - 5, y - 3, 10, 10), 0, 180 * 16)
        else:
            r = 6 if mode == "surprised" else 5
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            if robot:
                p.drawRoundedRect(QRectF(x - r, y - r - 1, r * 2, r * 2 + 2), 3, 3)
            else:
                p.drawEllipse(QPointF(x, y), r - 1, r)
                p.setBrush(QColor("white"))
                p.drawEllipse(QPointF(x + 1.5, y - 2), 1.6, 1.6)

    def draw_overlay(self, p):
        f = QFont()
        if self.state == "sleep":                          # Zzz
            f.setPointSize(11)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(120, 140, 180, 200))
            t = self.frame % 90
            for i in range(3):
                k = (t + i * 30) % 90
                p.drawText(QPointF(CX + 22 + k * 0.25, self.top_y + 15 - k * 0.35), "z")
        if self.heart_ticks > 0:                            # 하트
            f.setPointSize(14)
            p.setFont(f)
            p.setPen(QColor("#ff6b8b"))
            rise = 45 - self.heart_ticks
            p.drawText(QPointF(CX - 6, self.top_y + 5 - rise * 0.5), "♥")

    def draw_bubble(self, p):
        if self.bubble_ticks <= 0:
            return
        f = QFont()
        f.setPointSize(9)
        f.setBold(True)
        p.setFont(f)
        flags = Qt.AlignCenter | Qt.TextWordWrap
        br = p.fontMetrics().boundingRect(QRect(0, 0, W - 24, 60), flags, self.bubble)
        rect = QRectF(0, 0, br.width() + 16, br.height() + 10)
        rect.moveCenter(QPointF(CX, 4 + rect.height() / 2))
        p.setPen(QPen(QColor("#666"), 1.5))
        p.setBrush(QColor(255, 255, 255, 235))
        p.drawRoundedRect(rect, 8, 8)
        p.setPen(QColor("#333"))
        p.drawText(rect, flags, self.bubble)


def main():
    global W, H, CX, CY
    ap = argparse.ArgumentParser(description="데스크톱 펫 — cloud(몽글이), robot(볼트), 또는 내 이미지")
    ap.add_argument("chars", nargs="*", help="cloud, robot (여러 개 가능)")
    ap.add_argument("--image", action="append", default=[], metavar="경로",
                    help="내 이미지(png/gif/webp/jpg) 파일 또는 프레임 폴더. 여러 번 쓸 수 있음")
    ap.add_argument("--size", type=int, default=110, help="이미지 캐릭터 크기(px), 기본 110")
    ap.add_argument("--key", action="store_true", help="이미지 배경을 자동으로 투명하게 (흰 배경 등)")
    ap.add_argument("--facing", choices=["front", "right", "left"], default="front",
                    help="이미지 캐릭터가 보는 방향. right/left면 걷는 방향에 맞춰 좌우 반전")
    args = ap.parse_args()
    kinds = args.chars or ([] if args.image else ["cloud"])
    bad = [k for k in kinds if k not in CHARS]
    if bad:
        ap.error(f"알 수 없는 캐릭터: {', '.join(bad)} (가능: {', '.join(CHARS)})")

    size = max(40, args.size)
    W, H = max(150, size + 40), max(170, size + 70)
    CX, CY = W / 2, H - 50

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    dpr = app.primaryScreen().devicePixelRatio()
    for k in kinds:
        PETS.append(Pet(k))
    for path in args.image:
        sprite = load_sprite(path, size, dpr, args.key)
        name = Path(path).expanduser().stem or "pet"
        PETS.append(Pet("image", sprite=sprite, name=name, facing=args.facing))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
