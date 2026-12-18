"""Pick a sound piece sacrifice, the kind of move chess.com tends to mark "!!".

chess.com's exact rating method isn't public, so this is an approximation.
"""
from __future__ import annotations

import chess

VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
MIN_GIVEN_UP = 2        # pawns of material; a knight for a pawn, or rook for knight
MAX_COST = 50           # centipawns the sacrifice may be worse than the best move
MIN_AFTER = -50         # the mover must not end up clearly worse
ALREADY_WINNING = 500   # no brilliancy if an ordinary move already wins easily


def exchange_gain(board: chess.Board, square: chess.Square) -> int:
    """Material the side to move can win by capturing on `square` (0 if none)."""
    captures = [m for m in board.legal_moves if m.to_square == square and board.is_capture(m)]
    if not captures:
        return 0
    move = min(captures, key=lambda m: VALUE[board.piece_type_at(m.from_square)])
    won = VALUE[board.piece_type_at(square) or chess.PAWN]
    board.push(move)
    gain = won - exchange_gain(board, square)
    board.pop()
    return max(gain, 0)


def is_sacrifice(board: chess.Board, move: chess.Move) -> bool:
    """Does this move let the opponent win a piece (net of what it captured)?"""
    captured = 0
    if board.is_capture(move):
        captured = VALUE[board.piece_type_at(move.to_square) or chess.PAWN]
    after = board.copy(stack=False)
    after.push(move)
    offered = [
        square for square, piece in after.piece_map().items()
        if piece.color == board.turn and piece.piece_type not in (chess.PAWN, chess.KING)
    ]
    loss = max((exchange_gain(after, square) for square in offered), default=0)
    return loss - captured >= MIN_GIVEN_UP


def choose(board: chess.Board, infos: list[dict]) -> tuple[dict, bool]:
    """From the engine's top lines (best first), return (line, is_brilliant)."""
    def value(info):
        return info["score"].pov(board.turn).score(mate_score=100000)

    best = infos[0]
    ordinary = [value(i) for i in infos if not is_sacrifice(board, i["pv"][0])]
    if ordinary and max(ordinary) >= ALREADY_WINNING:
        return best, False
    for info in infos:
        score = value(info)
        if score >= max(value(best) - MAX_COST, MIN_AFTER) and is_sacrifice(board, info["pv"][0]):
            return info, True
    return best, False
