import threading
import time

from src.ui import ui_style as ui

# One entry per cube of the run: scramble length and seconds on the clock
RUN_CUBES = [(4, 60), (7, 90), (10, 120), (14, 180), (20, 240)]
FREEZE_SECONDS = 10
# Power card id: (button label, short name, key that plays it)
CARDS = {
    "undo": ("Extra undo", "Undo", "Z"),
    "peek": ("Solver peek", "Peek", "G"),
    "freeze": ("Freeze 10s", "Freeze", "Q"),
}


class RunMixin:
    """Roguelike Run: five cubes in a row with longer scrambles, and a power card picked
    between cubes. Undo works only with an undo card; the solver and the clock freeze
    only through their cards. Solo only, and nothing is recorded."""

    def init_run(self):
        self.run_cube = 0  # index of the cube being solved
        self.run_cards = dict.fromkeys(CARDS, 0)
        self.run_total_time = 0.0
        self.run_total_moves = 0
        self.run_freeze_until = 0.0
        self._run_frozen_elapsed = 0.0
        self._run_advancing = False  # the next scramble continues the run instead of starting one

    def in_run(self):
        return self.menu.get_selected_difficulty() == "roguelike"

    def run_frozen(self):
        return self.run_freeze_until > time.time()

    def run_setup_cube(self):
        """Time limit and scramble of the run's current cube. Starts a new run unless a card was
        just picked to go on to the next cube."""
        if not self._run_advancing:
            self.init_run()
        self._run_advancing = False
        self.run_freeze_until = 0.0
        moves, self.time_limit = RUN_CUBES[self.run_cube]
        return self._random_scramble(moves)

    def update_run(self):
        """Hold the clock still while a freeze card runs."""
        if not self.run_freeze_until or self.start_time is None:
            return
        now = time.time()
        if now < self.run_freeze_until:
            self.start_time = now - self._run_frozen_elapsed
        else:
            self.start_time = self.run_freeze_until - self._run_frozen_elapsed
            self.run_freeze_until = 0.0

    # ------------------------------------------------------------ cube results
    def run_cube_solved(self, solve_time):
        self.run_total_time += solve_time
        self.run_total_moves += self.move_counter
        self.run_freeze_until = 0.0
        if self.hint_expanded:
            self.close_hint_popup()
        total = len(RUN_CUBES)
        if self.run_cube + 1 >= total:
            tps = self.run_total_moves / self.run_total_time if self.run_total_time > 0 else 0
            self.results_window.show_results(self.run_total_moves, self.run_total_time, tps, "roguelike",
                                             {"cube_size": 3}, title="Cleared",
                                             subtitle=f"Roguelike Run  ·  All {total} cubes solved")
            return
        self.sound_manager.play("achievement")
        moves, seconds = RUN_CUBES[self.run_cube + 1]
        body = (f"Pick a power card for the rest of the run. Undo (Z) takes back one move, Peek (G) shows "
                f"the solver's next move, Freeze (Q) stops the clock for {FREEZE_SECONDS} seconds. "
                f"Next: a {moves} move scramble with {ui.format_clock(seconds)} on the clock.")
        buttons = [(label, "secondary", lambda card=card: self._run_pick(card))
                   for card, (label, _, _) in CARDS.items()]
        self.dialog.open(f"Cube {self.run_cube + 1} of {total} solved", body, buttons, cancel=None,
                         accent=ui.MODE_COLORS["roguelike"])

    def _run_pick(self, card):
        self.run_cards[card] += 1
        self.run_cube += 1
        self._run_advancing = True
        self.scramble_cube_by_difficulty("roguelike")

    def run_failed(self, elapsed):
        self.results_window.show_game_over(
            self.run_total_moves + self.move_counter, self.run_total_time + elapsed, "time_up", "roguelike",
            subtitle=f"Roguelike Run  ·  Ended on cube {self.run_cube + 1} of {len(RUN_CUBES)}")

    # ------------------------------------------------------------ cards
    def run_can_undo(self):
        if self.run_cards["undo"] > 0:
            return True
        self.show_banner("Undo needs an Extra undo card")
        return False

    def run_use_freeze(self):
        if self.run_cards["freeze"] <= 0:
            self.show_banner("No Freeze cards left")
            return
        if self.start_time is None:
            self.show_banner("The clock starts with your first move")
            return
        if self.cube_solved or self.game_over:
            return
        now = time.time()
        if not self.run_frozen():
            self._run_frozen_elapsed = now - self.start_time
        # A second card while frozen adds its seconds
        self.run_freeze_until = max(now, self.run_freeze_until) + FREEZE_SECONDS
        self.run_cards["freeze"] -= 1
        self.show_banner(f"Clock frozen for {FREEZE_SECONDS} seconds")

    def run_use_peek(self):
        if self.run_cards["peek"] <= 0:
            self.show_banner("No Solver peek cards left")
            return
        if (self.solver_is_running or self.renderer.is_animating or getattr(self, 'is_scrambling', False)
                or self.cube_solved):
            return
        self.solver_is_running = True
        threading.Thread(target=self._run_peek_worker, args=(self._cube_to_facelets(),), daemon=True).start()

    def _run_peek_worker(self, facelets):
        try:
            moves = self._get_solution_moves()
        finally:
            self.solver_is_running = False
        if not moves:
            self.show_banner("The solver could not read the cube")
            return
        if self._cube_to_facelets() != facelets:
            self.show_banner("The cube moved, press G again")  # the card is kept
            return
        self.run_cards["peek"] -= 1
        move = moves[0]
        # A half turn is played as two quarter turns of the same face
        self.hint_moves_sequence = [move[0]] * 2 if move.endswith("2") else [move]
        self.hint_moves_completed = 0
        direction = "counterclockwise" if "'" in move else "clockwise"
        self.hint_current_suggestion = (f"The solver's next move:\n{move}\n\nWatch the "
                                        f"{self._get_face_name(move[0])} face. The yellow arrow shows a "
                                        f"{direction} turn.")
        self.hint_banner_active = False
        self.hint_expanded = True
        self._enable_visual_hint()
