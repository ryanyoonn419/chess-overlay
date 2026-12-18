"""Stockfish (or any UCI engine) on a background thread."""
from __future__ import annotations

import os
import queue
import shutil
import subprocess
import threading

import chess
import chess.engine

import brilliant
from paths import RESOURCE_DIR

# Stops Windows from opening a console window for the engine.
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


def weakened(elo: int) -> tuple[dict, int | None]:
    """Engine options and depth cap for roughly this rating."""
    if elo < 1320:  # below Stockfish's lowest UCI_Elo
        return {"Skill Level": 0}, 1 if elo <= 1000 else 4
    return {"UCI_LimitStrength": True, "UCI_Elo": elo}, None


def find_engine() -> str | None:
    local = sorted(str(p) for p in (RESOURCE_DIR / "bin").glob("stockfish*") if p.is_file())
    candidates = [
        os.environ.get("STOCKFISH_PATH"), *local, shutil.which("stockfish"),
        "/opt/homebrew/bin/stockfish", "/usr/local/bin/stockfish",
    ]
    return next((c for c in candidates if c and os.access(c, os.X_OK)), None)


def alternatives(lines: list[dict], chosen: dict, count: int) -> list[dict]:
    """The chosen line followed by the next best ones that need a different arrow."""
    picked, arrows = [], set()
    for info in [chosen, *lines]:
        move = info["pv"][0]
        if (move.from_square, move.to_square) not in arrows and len(picked) < count:
            arrows.add((move.from_square, move.to_square))
            picked.append(info)
    return picked


def describe(board: chess.Board, info: dict) -> str:
    score = info["score"].white()
    if score.is_mate():
        value = f"mate in {abs(score.mate())} for {'White' if score.mate() > 0 else 'Black'}"
    else:
        value = f"{score.score() / 100:+.2f}"
    side = "White" if board.turn else "Black"
    return f"{side}: {board.san(info['pv'][0])}   ({value}, depth {info.get('depth', '?')})"


class EngineWorker:
    """Analyses the latest submitted position; older requests are dropped.

    `on_result(board, moves, texts, is_brilliant)` is called from the worker thread.
    """

    def __init__(self, path: str, on_result):
        self.path = path
        self.engine = chess.engine.SimpleEngine.popen_uci(path, **NO_WINDOW)
        self.on_result = on_result
        self.seconds = 1.0
        self.hunt_brilliant = False
        self.count = 3  # how many alternative moves to report
        self.elo: int | None = None  # None means full strength
        self.jobs: queue.Queue = queue.Queue()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def submit(self, board: chess.Board) -> None:
        self.jobs.put(board.copy())

    def _run(self) -> None:
        while True:
            board = self.jobs.get()
            while board is not None and not self.jobs.empty():
                board = self.jobs.get()
            if board is None:
                return
            try:
                if board.is_game_over():
                    self.on_result(board, [], [f"Game over: {board.result()}"], False)
                    continue
                limit = chess.engine.Limit(time=self.seconds)
                elo = self.elo
                if elo:
                    options, depth = weakened(elo)
                    limit.depth = depth
                    move = self.engine.play(board, limit, options=options).move
                    side = "White" if board.turn else "Black"
                    text = f"{side}: {board.san(move)}   (about {elo} Elo)"
                    self.on_result(board, [move], [text], False)
                    continue
                found = False
                count = self.count
                lines = self.engine.analyse(board, limit, multipv=6 if self.hunt_brilliant else count)
                chosen = lines[0]
                if self.hunt_brilliant:
                    chosen, found = brilliant.choose(board, lines)
                picked = alternatives(lines, chosen, count)
                texts = [describe(board, info) for info in picked]
                if found:
                    texts[0] = f"!! {texts[0]}"
                self.on_result(board, [info["pv"][0] for info in picked], texts, found)
            except chess.engine.EngineTerminatedError:
                self.engine = chess.engine.SimpleEngine.popen_uci(self.path, **NO_WINDOW)
                self.on_result(board, [], ["The engine quit on this position and was restarted."], False)
            except Exception as error:  # show engine failures instead of dying silently
                self.on_result(board, [], [f"Engine error: {error}"], False)

    def close(self) -> None:
        self.jobs.put(None)
        self.thread.join(timeout=self.seconds + 2)
        self.engine.quit()
