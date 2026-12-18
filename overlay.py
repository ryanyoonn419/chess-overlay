"""Chess overlay: draws an arrow for the engine's best move on any on-screen board.

For analysis, training and games against computers. Using engine help in games
against people breaks chess sites' fair-play rules.
"""
from __future__ import annotations

import sys
import time

import chess
import mss
import mss.tools
import numpy as np
from PyQt6.QtCore import QPoint, QPointF, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from engine import EngineWorker, find_engine
from paths import APP_DIR, RESOURCE_DIR
from tracker import GameTracker, black_at_bottom, is_start, screen_cell, to_placement
from vision import PieceSet, arrow_polygon, snap_to_grid

SAVE_FILE = APP_DIR / "calibration.npz"
LOG_FILE = APP_DIR / "overlay.log"
DEFAULT_PIECES = RESOURCE_DIR / "default_pieces.npz"  # Chess.com's default pieces
LOST_IMAGE = APP_DIR / "lost.png"  # board area as last seen when lost
POLL_MS = 300
COLOURS = ("#00aa50", "#ff9500", "#a855f7")  # best, second, third
BRILLIANT = "#1bacbe"
ALTERNATIVE_WIDTH = 0.7
UNKNOWN_PIECES = 0.2    # a template match poorer than this means another piece style
ON_TOP = (
    Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
)


PIXEL_RATIO = 1.0  # Windows screenshots are in real pixels, Qt's positions in scaled ones (125%, 150%...)


def grab(sct, x: int, y: int, w: int, h: int) -> np.ndarray:
    """Screenshot of a screen area as an RGB array."""
    r = PIXEL_RATIO
    shot = sct.grab({
        "left": round(x * r), "top": round(y * r), "width": round(w * r), "height": round(h * r),
    })
    return np.asarray(shot)[:, :, 2::-1]


class Highlight(QWidget):
    """Click-through window over the board.

    The screenshots include the arrow, so `arrow` is passed to the board reader,
    which skips the pixels underneath it.
    """

    def __init__(self):
        super().__init__(None, ON_TOP | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.arrows: list[tuple] = []  # ((row, col), (row, col), width)
        self.colours: list[str] = []

    def show_moves(self, moves, flipped: bool, brilliant: bool = False) -> None:
        """Draw an arrow per move; the first one is the recommendation."""
        self.arrows, self.colours = [], []
        for rank, move in enumerate(moves):
            cells = screen_cell(move.from_square, flipped), screen_cell(move.to_square, flipped)
            self.arrows.append((*cells, 1.0 if rank == 0 else ALTERNATIVE_WIDTH))
            self.colours.append(BRILLIANT if brilliant and rank == 0 else COLOURS[rank])
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        side = self.width() / 8
        for arrow, colour in reversed(list(zip(self.arrows, self.colours))):  # best on top
            fill = QColor(colour)
            fill.setAlpha(215)
            painter.setBrush(fill)
            points = arrow_polygon(*arrow) * side
            painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))


class Selector(QWidget):
    """Dimmed full-screen layer on which the user drags a square around the board."""

    selected = pyqtSignal(int, int, int)  # global x, y, side
    cancelled = pyqtSignal()

    def __init__(self, screen):
        super().__init__(None, ON_TOP)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(screen.geometry())
        self.start: QPoint | None = None
        self.box = QRect()

    def mousePressEvent(self, event):
        self.start = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self.start is None:
            return
        delta = event.position().toPoint() - self.start
        side = max(abs(delta.x()), abs(delta.y()))
        x = self.start.x() if delta.x() >= 0 else self.start.x() - side
        y = self.start.y() if delta.y() >= 0 else self.start.y() - side
        self.box = QRect(x, y, side, side)
        self.update()

    def mouseReleaseEvent(self, _event):
        self.close()
        if self.box.width() >= 160:
            corner = self.mapToGlobal(self.box.topLeft())
            self.selected.emit(corner.x(), corner.y(), self.box.width())
        else:
            self.cancelled.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            self.cancelled.emit()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 70))
        painter.setPen(QPen(QColor("#00c853"), 2))
        painter.drawRect(self.box)
        painter.setPen(QColor("white"))
        painter.drawText(40, 60, "Drag from one corner of the board to the opposite corner. Esc cancels.")


class Panel(QWidget):
    result = pyqtSignal(object, object, object, bool)  # board, moves, texts, brilliant

    def __init__(self):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("Chess overlay")
        self.sct = mss.MSS()
        self.pieces: PieceSet | None = None
        self.region: list[int] | None = None  # x, y, side
        self.tracker = GameTracker()
        self.highlight = Highlight()
        self.engine: EngineWorker | None = None
        self.selector: Selector | None = None
        self.previous_reading = None
        self.analysed_fen = None
        self.selecting = False
        self.synced = False  # has the board been followed since launch?
        self.last_image = None
        self.last_logged = None
        LOG_FILE.write_text("")

        self.move_label = QLabel("No move yet")
        self.move_label.setStyleSheet("font-size: 20px; font-weight: bold;")
        self.others = QLabel()  # alternative moves, in their arrow colours
        self.others.setStyleSheet("font-size: 15px;")
        self.status = QLabel()
        self.status.setWordWrap(True)

        self.think = QComboBox()
        for seconds in (0.3, 1.0, 3.0):
            self.think.addItem(f"Think {seconds}s", seconds)
        self.think.setCurrentIndex(1)
        self.think.currentIndexChanged.connect(self.reanalyse)

        self.count = QComboBox()
        for n in (1, 2, 3):
            self.count.addItem(f"{n} arrow{'s' if n > 1 else ''}", n)
        self.count.setCurrentIndex(2)
        self.count.currentIndexChanged.connect(self.reanalyse)

        self.strength = QComboBox()
        self.strength.addItem("Bot strength: maximum", 0)
        for elo in (1000, 1200, 1400, 1600, 1800, 2000, 2200, 2500):
            self.strength.addItem(f"Bot strength: about {elo} Elo", elo)
        self.strength.currentIndexChanged.connect(self.strength_changed)

        self.hunt = QCheckBox("Look for brilliant (!!) sacrifices")
        self.hunt.toggled.connect(self.reanalyse)

        self.puzzle = QCheckBox("Puzzle mode: pick up any new position (you at the bottom to move)")
        self.puzzle.setChecked(True)

        def button(text, slot):
            b = QPushButton(text)
            b.clicked.connect(slot)
            return b

        row1 = QHBoxLayout()
        row1.addWidget(button("Calibrate board", self.select_board))
        row1.addWidget(self.think)
        row1.addWidget(self.count)
        row2 = QHBoxLayout()
        row2.addWidget(button("Resync: White to move", lambda: self.resync(chess.WHITE)))
        row2.addWidget(button("Resync: Black to move", lambda: self.resync(chess.BLACK)))
        layout = QVBoxLayout(self)
        for item in (self.move_label, self.others, self.status):
            layout.addWidget(item)
        layout.addWidget(self.puzzle)
        layout.addWidget(self.strength)
        layout.addWidget(self.hunt)
        layout.addLayout(row1)
        layout.addLayout(row2)

        self.result.connect(self.on_result)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(POLL_MS)
        self.start_engine()
        self.restore()

    # -- setup ---------------------------------------------------------------

    def strength_changed(self):
        # A limited bot plays one move; alternatives and sacrifices need full strength.
        full = not self.strength.currentData()
        self.count.setEnabled(full)
        self.hunt.setEnabled(full)
        self.reanalyse()

    def start_engine(self):
        path = find_engine()
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Select the Stockfish program")
        if not path:
            self.status.setText("Stockfish not found. See README.md, then restart.")
            return
        try:
            self.engine = EngineWorker(path, self.result.emit)
        except Exception as error:
            self.status.setText(f"Could not start the engine: {error}")

    def restore(self):
        if SAVE_FILE.exists():
            try:
                self.pieces, self.region = PieceSet.load(SAVE_FILE)
            except Exception:  # damaged file: just ask for a new calibration
                self.status.setText("Saved calibration is unreadable. Press Calibrate board.")
                return
            self.place_highlight()
            self.status.setText("Loaded last calibration. If the board moved, calibrate again.")
        elif DEFAULT_PIECES.exists():
            try:
                self.pieces, _ = PieceSet.load(DEFAULT_PIECES)
            except Exception:
                return
            self.status.setText("Open a board or puzzle on screen, then press Calibrate board.")
        elif self.engine:
            self.status.setText("Open a board at the starting position, then press Calibrate board.")

    def select_board(self):
        self.highlight.show_moves([], False)
        self.highlight.hide()
        self.analysed_fen = None  # redraw the arrow afterwards
        self.selecting = True  # the old board area is kept in case this is cancelled
        self.selector = Selector(self.screen())
        self.selector.selected.connect(self.calibrate)
        self.hide()
        self.selector.cancelled.connect(self.stop_selecting)
        self.selector.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.selector.show()
        self.selector.activateWindow()

    def calibrate(self, x, y, side):
        # Wait for the dimmed layer to disappear before taking the screenshot.
        # The panel stays hidden until then, in case it sits on top of the board.
        QTimer.singleShot(400, lambda: self.finish_calibration(x, y, side))

    def finish_calibration(self, x, y, side):
        pad = side // 10
        img = grab(self.sct, x - pad, y - pad, side + 2 * pad, side + 2 * pad)
        scale = img.shape[1] / (side + 2 * pad)  # 2.0 on Retina screens
        px, py, ps = snap_to_grid(img, round(pad * scale), round(pad * scale), round(side * scale))
        try:
            pieces = PieceSet.calibrate(img[py:py + ps, px:px + ps])
            tracker = GameTracker()
            bottom = "Black" if pieces.flipped else "White"
            message = f"Calibrated, {bottom} at the bottom. Watching the board."
        except ValueError:
            # Not the starting position: read it with the pieces learned earlier.
            try:
                pieces, tracker, message = self.join_game(img[py:py + ps, px:px + ps])
            except ValueError as error:
                self.status.setText(str(error))
                self.stop_selecting()
                return
        self.pieces, self.tracker = pieces, tracker
        self.region = [round(x - pad + px / scale), round(y - pad + py / scale), round(ps / scale)]
        pieces.save(SAVE_FILE, self.region)
        self.analysed_fen = None
        self.previous_reading = None
        self.place_highlight()
        self.stop_selecting()
        self.move_off_board()
        self.status.setText(message)

    def join_game(self, board_img):
        """Pick up a game in progress, assuming it is the bottom player's turn."""
        learn_first = (
            "Can't read this position. A new piece style has to be learned once from the "
            "starting position. Otherwise check the selected area and Screen Recording permission."
        )
        if self.pieces is None:
            raise ValueError(learn_first)
        symbols = self.pieces.read(board_img)
        if self.pieces.worst > UNKNOWN_PIECES:
            raise ValueError(learn_first)

        flipped = black_at_bottom(symbols)
        placement = to_placement(symbols, flipped)
        tracker = GameTracker()
        for turn in (chess.BLACK, chess.WHITE) if flipped else (chess.WHITE, chess.BLACK):
            try:
                tracker.resync(placement, turn)
                break
            except ValueError:
                continue
        else:
            raise ValueError(learn_first)
        self.pieces.flipped = flipped
        side = "White" if tracker.board.turn else "Black"
        other = "Black" if tracker.board.turn else "White"
        return self.pieces, tracker, (
            f"Joined the game, {side} to move. If it is {other}'s turn, press Resync: {other} to move."
        )

    def stop_selecting(self):
        self.selecting = False
        self.show()
        if self.region:
            self.highlight.show()

    def move_off_board(self):
        """Put the panel beside the board so it does not hide any squares."""
        board = QRect(*self.region[:2], self.region[2], self.region[2])
        if not self.frameGeometry().intersects(board):
            return
        area = self.screen().availableGeometry()
        width = self.frameGeometry().width()
        right = board.right() + 12
        left = board.left() - width - 12
        x = right if right + width <= area.right() else max(left, area.left())
        self.move(x, board.top())

    def place_highlight(self):
        x, y, side = self.region
        self.highlight.show_moves([], False)
        self.highlight.setGeometry(x, y, side, side)
        self.highlight.show()

    # -- running -------------------------------------------------------------

    def read_board(self):
        x, y, side = self.region
        self.last_image = grab(self.sct, x, y, side, side)
        symbols = self.pieces.read(self.last_image, self.highlight.arrows)
        # A new game may have the other colour at the bottom.
        if is_start(to_placement(symbols, not self.pieces.flipped)):
            self.pieces.flipped = not self.pieces.flipped
            self.tracker = GameTracker()
            self.analysed_fen = None
            self.highlight.show_moves([], False)
        return to_placement(symbols, self.pieces.flipped)

    def poll(self):
        if self.selecting or not (self.pieces and self.region):
            return
        reading = self.read_board()
        # Act only on two identical readings, which skips move animations.
        stable = reading == self.previous_reading
        self.previous_reading = reading
        if not stable:
            return
        state = self.tracker.update(reading)
        self.log(state, reading)
        if state == "lost" and (not self.synced or self.puzzle.isChecked()):
            # Launched mid-game, or a puzzle changed the position: pick it up from here.
            try:
                _, self.tracker, message = self.join_game(self.last_image)
            except ValueError:
                pass
            else:
                self.synced = True
                self.status.setText(message)
                self.reanalyse()
                return
        self.synced = self.synced or state != "lost"
        if state == "lost":
            self.clear_move()
            self.status.setText(
                "Can't follow the board. Uncover it, or press the Resync button for whoever moves."
            )
        elif self.tracker.board.fen() != self.analysed_fen:
            if not self.status.text().startswith("Joined"):
                self.status.setText("Watching the board.")
            self.reanalyse()

    def log(self, state, reading):
        """Record what was seen whenever it changes, to diagnose tracking trouble."""
        entry = (state == "lost", reading)
        if entry == self.last_logged:
            return
        self.last_logged = entry
        rows = [
            " ".join(reading.get(chess.square(f, r), ".") for f in range(8))
            for r in range(7, -1, -1)
        ]
        with LOG_FILE.open("a") as log:
            log.write(f"{time.strftime('%H:%M:%S')} {state} arrows={self.highlight.arrows}\n")
            log.write(f"expected {self.tracker.board.fen()}\n" + "\n".join(rows) + "\n\n")
        if state == "lost":
            height, width = self.last_image.shape[:2]
            mss.tools.to_png(self.last_image.tobytes(), (width, height), output=str(LOST_IMAGE))

    def clear_move(self):
        self.analysed_fen = None
        self.highlight.show_moves([], False)
        self.others.clear()
        self.move_label.setText("No move")

    def reanalyse(self):
        if not (self.engine and self.pieces):
            return
        self.engine.seconds = self.think.currentData()
        self.engine.hunt_brilliant = self.hunt.isChecked()
        self.engine.count = self.count.currentData()
        self.engine.elo = self.strength.currentData() or None
        self.others.clear()
        self.analysed_fen = self.tracker.board.fen()
        self.highlight.show_moves([], False)
        self.move_label.setText("Thinking...")
        self.engine.submit(self.tracker.board)

    def resync(self, turn):
        if not (self.pieces and self.region):
            self.status.setText("Calibrate first.")
            return
        self.read_board()  # takes a fresh screenshot
        symbols = self.pieces.read(self.last_image, self.highlight.arrows)
        flipped = black_at_bottom(symbols)
        try:
            self.tracker.resync(to_placement(symbols, flipped), turn)
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.pieces.flipped = flipped
        self.synced = True
        bottom = "Black" if flipped else "White"
        self.status.setText(f"Resynced, {bottom} at the bottom. Watching the board.")
        self.reanalyse()

    def on_result(self, board, moves, texts, brilliant):
        if board.fen() != self.analysed_fen:
            return  # the position changed while the engine was thinking
        self.move_label.setText(texts[0])
        self.highlight.show_moves(moves, self.pieces.flipped, brilliant)
        self.others.setText("<br>".join(
            f'<span style="color:{colour}">&#9632;</span> {text}'
            for colour, text in zip(self.highlight.colours, texts)
        ) if len(texts) > 1 else "")

    def closeEvent(self, event):
        self.timer.stop()
        self.highlight.close()
        if self.engine:
            self.engine.close()
        event.accept()
        QApplication.quit()


def main():
    global PIXEL_RATIO
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(RESOURCE_DIR / "icon.ico")))
    if sys.platform == "win32":
        PIXEL_RATIO = app.primaryScreen().devicePixelRatio()
    app.setQuitOnLastWindowClosed(False)  # the panel hides during selection
    panel = Panel()
    panel.show()
    if panel.region:
        QTimer.singleShot(200, panel.move_off_board)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
