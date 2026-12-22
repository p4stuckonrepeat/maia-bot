"""One line per game and mover. Forgetting strategy never erases draw history."""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field

import chess

from bot.style_memory import StyleMemory

# Two four-ply cycles, counting the candidate as the last ply.
DRAW_CANDIDATE_PLY = 7


def position_hash(board: chess.Board) -> str:
    return hashlib.sha1(board.fen().rsplit(" ", 2)[0].encode()).hexdigest()[:16]


def material_cp(board: chess.Board) -> int:
    """Fallback for book positions or practice requests without an evaluator."""
    values = {
        chess.PAWN: 100,
        chess.KNIGHT: 320,
        chess.BISHOP: 330,
        chess.ROOK: 500,
        chess.QUEEN: 900,
    }
    return sum(
        value
        * (
            len(board.pieces(piece, board.turn))
            - len(board.pieces(piece, not board.turn))
        )
        for piece, value in values.items()
    )


def style_tag(board: chess.Board, candidate: chess.Move) -> str:
    """Cheap intent proxy, shared by both selectors and the audit."""
    if board.is_capture(candidate) or board.gives_check(candidate):
        return "aggression"
    if board.piece_type_at(candidate.from_square) == chess.PAWN or board.is_castling(
        candidate
    ):
        return "structure"
    if board.piece_type_at(candidate.from_square) in (chess.ROOK, chess.KING):
        return "technique"
    return "neutral"


@dataclass(frozen=True)
class MemoryConfig:
    plan_abandon_moves: int = 4
    forget_probability: float = 0.08
    repetition_accept_eval_below: int = -200
    transposition_reuse: bool = True
    repetition_timing_bump_sec: float = 0.4

    def __post_init__(self) -> None:
        if (
            self.plan_abandon_moves < 1
            or not 0 <= self.forget_probability <= 1
            or self.repetition_timing_bump_sec < 0
        ):
            raise ValueError("Invalid memory settings")


@dataclass(frozen=True)
class LineNode:
    board_hash: str
    move: chess.Move
    eval_cp: int
    plan_tag: str
    depth_in_plan: int


@dataclass
class LineMemory:
    nodes: dict[str, LineNode] = field(default_factory=dict)
    seen: dict[str, int] = field(default_factory=dict)
    plan: str = ""
    plan_age: int = 0
    config: MemoryConfig = field(default_factory=MemoryConfig)
    rng: random.Random = field(default_factory=random.Random)
    children: dict[str, int] = field(default_factory=dict)

    def remember(
        self, board: chess.Board, move: chess.Move, eval_cp: int, plan: str
    ) -> LineNode:
        key = position_hash(board)
        if self.plan_age >= self.config.plan_abandon_moves or plan != self.plan:
            self.plan_age = 0
        self.plan = plan
        self.plan_age += 1
        self.seen[key] = self.seen.get(key, 0) + 1
        child = self.child_key(board, move)
        self.children[child] = self.children.get(child, 0) + 1
        node = LineNode(key, move, eval_cp, plan, self.plan_age)
        self.nodes[key] = node
        return node

    @staticmethod
    def child_key(board: chess.Board, move: chess.Move) -> str:
        child = board.copy(stack=False)
        child.push(move)
        return position_hash(child)

    def is_repetition(self, board: chess.Board) -> bool:
        return self.seen.get(position_hash(board), 0) >= 2

    def transposition(self, board: chess.Board) -> LineNode | None:
        key = position_hash(board)
        if not self.config.transposition_reuse:
            return None
        if key in self.nodes and self.rng.random() < self.config.forget_probability:
            del self.nodes[key]
        return self.nodes.get(key)

    def plan_continues(self, board: chess.Board, candidate: chess.Move) -> bool:
        return (
            not self.plan
            or self.plan_age > self.config.plan_abandon_moves
            or style_tag(board, candidate) in (self.plan, "neutral")
        )

    def prepare(
        self, board: chess.Board, style: StyleMemory, eval_cp: int = 0
    ) -> DecisionMemory:
        """One lookup per turn, never one forget roll per candidate."""
        match = position_hash(board) in self.nodes
        node = self.transposition(board)
        if self.plan_age >= self.config.plan_abandon_moves:
            self.plan, self.plan_age = "", 0
        if node:
            if node.plan_tag != self.plan:
                self.plan_age = 0
            self.plan = node.plan_tag
        return DecisionMemory(
            self,
            style,
            board,
            eval_cp,
            match,
            node is not None,
            self.is_repetition(board) or board.is_repetition(2),
        )


@dataclass
class DecisionMemory:
    """Score only eligible moves, then record the final post-guard choice."""

    line: LineMemory
    style: StyleMemory
    board: chess.Board
    eval_cp: int
    matched: bool
    reused: bool
    repetition: bool
    evaluated: bool = False
    elo: int | None = None

    @property
    def bump(self) -> float:
        return (
            self.line.config.repetition_timing_bump_sec
            if self.reused or self.repetition
            else 0.0
        )

    def threefold(self, move: chess.Move) -> bool:
        # HTTP history is truncated. Count previously chosen children as well.
        # Three occurrences require at least two four-ply cycles. Pawn moves
        # and captures reset the reversible history even with a partial FEN.
        if self.board.halfmove_clock < DRAW_CANDIDATE_PLY or self.board.is_zeroing(move):
            return False
        if self.line.children.get(self.line.child_key(self.board, move), 0) >= 2:
            return True
        child = self.board.copy()
        child.push(move)
        return child.is_repetition(3)

    def adjustment(self, move: chess.Move) -> float:
        tag = style_tag(self.board, move)
        coherence, penalty = self.style.config.weights_for(self.elo)
        score = self.style.current_style().get(tag, 0.0)
        if self.line.plan and self.line.plan_age <= self.line.config.plan_abandon_moves:
            score += coherence * (
                1 if self.line.plan_continues(self.board, move) else -1
            )
        if (
            self.eval_cp > self.line.config.repetition_accept_eval_below
            and self.threefold(move)
        ):
            score -= penalty
        return score

    def commit(self, move: chess.Move) -> dict:
        tag = self.line.plan or style_tag(self.board, move)
        threefold = self.threefold(move)
        node = self.line.remember(self.board, move, self.eval_cp, tag)
        return {
            "board_hash": node.board_hash,
            "chosen_move": move.uci(),
            "eval_cp": self.eval_cp,
            "plan_tag": node.plan_tag,
            "plan_age": node.depth_in_plan,
            "is_repetition": self.repetition,
            "is_transposition": self.matched,
            "plan_reused": self.reused,
            "threefold": threefold,
        }
