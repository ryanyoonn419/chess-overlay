"""Turn successive board readings into a game with turn, castling and en passant."""
from __future__ import annotations

import chess


def to_placement(screen_symbols: list[str | None], flipped: bool) -> dict[int, str]:
    """Map 64 screen-order symbols to {chess square: symbol}."""
    placement = {}
    for i, symbol in enumerate(screen_symbols):
        if symbol is None:
            continue
        row, col = divmod(i, 8)
        square = chess.square(7 - col, row) if flipped else chess.square(col, 7 - row)
        placement[square] = symbol
    return placement


def black_at_bottom(screen_symbols: list[str | None]) -> bool:
    """Guess the orientation mid-game: White's pieces sit mostly on White's side."""
    def mean_row(white: bool) -> float:
        rows = [i // 8 for i, s in enumerate(screen_symbols) if s and s.isupper() == white]
        return sum(rows) / max(len(rows), 1)

    return mean_row(True) < mean_row(False)  # White's pieces are higher on screen


def screen_cell(square: int, flipped: bool) -> tuple[int, int]:
    """(row, col) on screen for a chess square."""
    file, rank = chess.square_file(square), chess.square_rank(square)
    return (rank, 7 - file) if flipped else (7 - rank, file)


def placement_of(board: chess.Board) -> dict[int, str]:
    return {sq: piece.symbol() for sq, piece in board.piece_map().items()}


def colours(placement: dict[int, str]) -> dict[int, bool]:
    """Which squares are occupied and by which colour (True = White).

    Moves are matched on this alone, because telling a bishop from a pawn in a
    fancy piece set is far less reliable than telling white from black.
    """
    return {sq: symbol.isupper() for sq, symbol in placement.items()}


def agreement(board: chess.Board, placement: dict[int, str]) -> int:
    """Number of squares whose piece type was also read as expected."""
    return sum(placement.get(sq) == symbol for sq, symbol in placement_of(board).items())


def is_start(placement: dict[int, str]) -> bool:
    start = chess.Board()
    return colours(placement) == colours(placement_of(start)) and agreement(start, placement) >= 26


def is_possible(board: chess.Board) -> bool:
    """Could this material occur in a game? Stockfish quits on positions that can't."""
    for colour in chess.COLORS:
        def count(piece_type):
            return len(board.pieces(piece_type, colour))

        promoted = sum(
            max(count(piece_type) - at_start, 0)
            for piece_type, at_start in (
                (chess.KNIGHT, 2), (chess.BISHOP, 2), (chess.ROOK, 2), (chess.QUEEN, 1),
            )
        )
        if count(chess.PAWN) + promoted > 8:
            return False
    return board.is_valid()


class GameTracker:
    def __init__(self):
        self.board = chess.Board()

    def update(self, placement: dict[int, str]) -> str:
        """Returns 'same', 'changed', or 'lost' (no legal explanation)."""
        seen = colours(placement)
        if seen == colours(placement_of(self.board)):
            return "same"
        if is_start(placement):
            self.board = chess.Board()
            return "changed"

        # Takeback or browsing back through the move list.
        past = self.board.copy()
        while past.move_stack:
            past.pop()
            if colours(placement_of(past)) == seen:
                self.board = past
                return "changed"

        # One move, or two if the opponent replied between two screenshots.
        for depth in (1, 2):
            found = list(self._find(self.board.copy(), seen, depth))
            if found:
                # Several candidates (e.g. promotion choices): trust the piece types.
                self.board = max(found, key=lambda b: agreement(b, placement))
                return "changed"
        return "lost"

    def _find(self, board, target, depth):
        for move in list(board.legal_moves):
            board.push(move)
            if depth > 1:
                yield from self._find(board, target, depth - 1)
            elif colours(placement_of(board)) == target:
                yield board.copy()
            board.pop()

    def resync(self, placement: dict[int, str], turn: chess.Color) -> None:
        """Start from an arbitrary position. Raises ValueError if it is impossible."""
        board = chess.Board(None)
        for square, symbol in placement.items():
            board.set_piece_at(square, chess.Piece.from_symbol(symbol))
        board.turn = turn
        # Assume castling is allowed wherever king and rook are still at home.
        board.castling_rights = chess.BB_A1 | chess.BB_H1 | chess.BB_A8 | chess.BB_H8
        board.castling_rights = board.clean_castling_rights()
        if not is_possible(board):
            raise ValueError(
                "Not a possible position. Let go of any piece you're dragging, "
                "check the side to move and the selected area."
            )
        self.board = board
