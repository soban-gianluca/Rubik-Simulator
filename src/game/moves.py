import time
from src.rubiks_cube import RubiksCube, CUBE_SIZES, turn_names


class MovesMixin:
    """Cube moves, undo and scrambling."""

    def equipped_cube_size(self):
        """The cube size picked in Customization, or 3 if it is unknown or no longer unlocked."""
        size = self.settings.settings.get("cube_size", 3)
        manager = getattr(self, "achievements_manager", None)
        if size not in CUBE_SIZES or (CUBE_SIZES[size] and manager is not None
                                      and not manager.is_unlocked(CUBE_SIZES[size])):
            return 3
        return size

    def cube_size_lock(self, difficulty=None):
        """Why only the 3x3 can be played right now (multiplayer, the Daily Cube, the Run), or None."""
        mp = getattr(self, "mp", None)  # the menu builds its pages before multiplayer is set up
        if mp and (mp.in_lobby() or mp.phase == "waiting"):
            return "Multiplayer is played on the 3x3."
        if (difficulty or self.menu.get_selected_difficulty()) == "daily_cube":
            return "The Daily Cube is played on the 3x3, the same for everyone."
        if (difficulty or self.menu.get_selected_difficulty()) == "roguelike":
            return "Roguelike Run is played on the 3x3, the cube its solver card knows."
        return None

    def cube_size_for(self, difficulty):
        """Size of the cube a mode is played on: the picked size, or the 3x3 where only it is allowed."""
        return 3 if self.cube_size_lock(difficulty) else self.equipped_cube_size()

    def active_cube_size(self):
        return self.cube_size_for(self.menu.get_selected_difficulty())

    def apply_cube_size(self):
        """The size to play changed (picked in Customization, or a lobby was entered or left): put
        that cube in now. A solo game in progress restarts in the same mode on it."""
        difficulty = self.menu.get_selected_difficulty()
        size = self.cube_size_for(difficulty)
        if self.renderer.rubiks_cube.n == size:
            return
        if getattr(self, '_ever_started', False) and not self.cube_size_lock(difficulty):
            self.scramble_cube_by_difficulty(difficulty)
            return
        # Behind the main menu or waiting in a lobby (a match brings its own scramble): a solved cube
        self.renderer.is_animating = False
        self.renderer.pending_move = None
        self.renderer.animation_cubes = []
        self.renderer.rubiks_cube = RubiksCube(size)
        self.renderer.update_cube_colors()

    def can_make_move(self):
        # no new moves while animating or after game over
        if self.renderer.is_animating or self.game_over:
            return False
        
        # moves are allowed while scrambling
        if hasattr(self, 'is_scrambling') and self.is_scrambling:
            return True
        
        if self.cube_solved:
            return False

        # Multiplayer: no moves during the countdown or after finishing
        if self.mp_blocks_moves():
            return False
        
        if self.move_limit is not None and self.move_counter >= self.move_limit:
            return False
        
        return True
    
    def execute_cube_move(self, move_notation):
        if not self.can_make_move():
            return

        # The middle slices exist on odd cubes only
        if not self.renderer.rubiks_cube.is_valid_move(move_notation):
            n = self.renderer.rubiks_cube.n
            self.show_banner(f"The {n}x{n} cube has no middle slice")
            return

        # does the move match the suggested hint move
        hint_move_matches = False
        if self.hint_expanded and len(self.hint_moves_sequence) > 0:
            if self.hint_moves_completed < len(self.hint_moves_sequence):
                expected_move = self.hint_moves_sequence[self.hint_moves_completed]
                if move_notation == expected_move:
                    hint_move_matches = True
                    self.debug_print(f"Hint move matched! {move_notation}")
                else:
                    self.debug_print(f"Move {move_notation} doesn't match expected hint move {expected_move}")
        
        # reset the hint timer, passing whether the move matched
        self.reset_hint_timer(hint_move_matches)
        
        # the timer starts only outside scrambling
        if not hasattr(self, 'is_scrambling') or not self.is_scrambling:
            if self.start_time is None:
                self.start_time = time.time()

        face_name = move_notation.replace("'", "")
        clockwise = "'" not in move_notation
        
        if self.renderer.start_face_animation(face_name, clockwise):
            self.sound_manager.play_random_cube_sound()
            
            # the move to execute when the animation completes
            self.renderer.pending_move = move_notation
            
            # the move counter counts only outside scrambling
            if not hasattr(self, 'is_scrambling') or not self.is_scrambling:
                self.move_counter += 1
                self.mp_record_move(move_notation)
                self.debug_print(f"Move {self.move_counter}: {move_notation} (animating)")
                
                # check the move limit after incrementing
                if (self.move_limit is not None and 
                    self.move_counter >= self.move_limit and 
                    not self.cube_solved):
                    # warn when the move limit is reached
                    self.show_banner(f"Move limit reached ({self.move_counter} of {self.move_limit})")
            else:
                self.debug_print(f"Scramble move: {move_notation} (animating)")
    
    def undo_move(self):
        # no undo while animating
        if self.renderer.is_animating:
            return

        # Multiplayer races share one move count: no undo
        if self.mp.in_match():
            self.show_banner("Undo is off in multiplayer")
            return

        # Roguelike Run: each undo spends an undo card
        if self.in_run() and not self.run_can_undo():
            return
        
        # undo is allowed at the move limit so the player can recover
        # after game over for other reasons (time limit and so on) undo stays disabled
        if self.game_over and hasattr(self, 'game_over_reason') and self.game_over_reason != "moves_exceeded":
            self.debug_print("Cannot undo: Game is over")
            return
        
        if self.renderer.rubiks_cube.undo_last_move():
            self.sound_manager.play_random_cube_sound()
            if self.move_limit is not None and self.move_counter >= self.move_limit:
                self.undo_at_limit = True
            self.enqueue_achievement_notifications(self.achievements_manager.record_undo())

            if self.in_run():
                self.run_cards["undo"] -= 1
            self.renderer.update_cube_colors()
            self.move_counter = max(0, self.move_counter - 1)
            self.debug_print(f"Move undone. Move count: {self.move_counter}")
            
            # the move limit game over ends once an undo frees a move
            if (self.game_over and hasattr(self, 'game_over_reason') and 
                self.game_over_reason == "moves_exceeded" and 
                self.move_limit is not None and self.move_counter < self.move_limit):
                self.game_over = False
                self.game_over_reason = None
                # close the results window if it is open
                if self.results_window.active:
                    self.results_window.close_results()
                self.show_banner(f"Undo gave you a move back ({self.move_counter} of {self.move_limit})")
        else:
            self.debug_print("No moves to undo")
    
    def scramble_cube(self):
        self.sound_manager.play_random_cube_sound()
        
        self.renderer.rubiks_cube.scramble(25)
        self.renderer.update_cube_colors()
        self.move_counter = 0
        self.start_time = None
        self.cube_solved = False
        self.debug_print("Cube scrambled!")
        
        # record the scramble for achievements and show any unlocked
        newly_unlocked = self.achievements_manager.record_scramble()
        if newly_unlocked:
            self.enqueue_achievement_notifications(newly_unlocked, delay_seconds=0.0)
    
    SCRAMBLE_AXIS = {'R': 'x', 'L': 'x', 'M': 'x', 'U': 'y', 'D': 'y', 'E': 'y', 'F': 'z', 'B': 'z', 'S': 'z'}

    def _random_scramble(self, num_moves, face_turns_only=False, n=3):
        """Random move list for an n cube. Consecutive moves never share an axis, so they cannot
        cancel each other out (R R', R L R' L') and leave the cube solved."""
        import random
        moves = turn_names(n, face_turns_only)
        axis = lambda move: self.SCRAMBLE_AXIS[move.rstrip("'")[-1]]
        sequence = []
        for _ in range(num_moves):
            last_axis = axis(sequence[-1]) if sequence else None
            sequence.append(random.choice([m for m in moves if axis(m) != last_axis]))
        return sequence

    def _scramble_solvable_within(self, max_moves, num_moves, attempts=10):
        """Face-turn scramble that the hint solver (G key) solves in at most `max_moves` game moves, counting a half turn as two clicks. Slice moves are left out because the solver only turns faces and they would inflate its solution. Returns None if none is found."""
        from src import solver
        for _ in range(attempts):
            sequence = self._random_scramble(num_moves, face_turns_only=True)
            cube = RubiksCube()
            for move in sequence:
                cube.execute_move(move)
            try:
                solution = solver.solve(self._cube_to_facelets(cube), max_depth=max_moves, timeout=2)
            except Exception:
                return None
            if solution.startswith('Error'):
                continue
            if sum(2 if turn.endswith('2') else 1 for turn in solution.split()) <= max_moves:
                return sequence
        return None

    def animated_scramble_cube(self, num_moves, sequence=None):
        scramble_sequence = sequence if sequence is not None else self._random_scramble(num_moves)
        num_moves = len(scramble_sequence)

        self._start_scramble(scramble_sequence)
        self.debug_print(f"Starting fast animated scramble with {num_moves} moves: {' '.join(scramble_sequence)}")

    def _start_scramble(self, scramble_sequence, instant=False):
        """Play a scramble, or apply it at once when "Show scramble animation" is off."""
        if instant or not self.settings.settings.get("show_scramble_animation", True):
            for move in scramble_sequence:
                self.renderer.rubiks_cube.execute_move(move)
            self.renderer.update_cube_colors()
            # An empty queue lets update_animated_scramble() finish the setup next frame
            self.scramble_queue = []
            self.is_scrambling = True
            return

        # save the original animation duration unless a scramble is already running, then scramble faster
        if not hasattr(self, 'original_animation_duration'):
            self.original_animation_duration = self.renderer.animation_duration
        self.renderer.animation_duration = 0.1  # 100 ms instead of 300 ms

        self.scramble_queue = scramble_sequence.copy()
        self.is_scrambling = True
        self.scramble_start_time = time.time()
    
    def animated_daily_scramble_cube(self, num_moves=20):
        """Animated daily scramble. All players get the same one for the current UTC date."""
        
        scramble_sequence = self.renderer.rubiks_cube.get_daily_scramble_sequence(num_moves)
        
        self._start_scramble(scramble_sequence)
        self.debug_print(f"Starting daily scramble with {num_moves} moves: {' '.join(scramble_sequence)}")
    
    def update_animated_scramble(self):
        if not hasattr(self, 'is_scrambling') or not self.is_scrambling:
            return
        
        # wait for the running animation before the next move
        if self.renderer.is_animating:
            return
        
        # more moves left in the queue
        if hasattr(self, 'scramble_queue') and self.scramble_queue:
            next_move = self.scramble_queue.pop(0)
            self.execute_cube_move(next_move)
            self.debug_print(f"Scramble move: {next_move} ({len(self.scramble_queue)} moves remaining)")
        else:
            self.is_scrambling = False
            self.move_counter = 0  # the move counter resets after scrambling
            self.start_time = None
            
            # restore the original animation duration
            if hasattr(self, 'original_animation_duration'):
                self.renderer.animation_duration = self.original_animation_duration
                delattr(self, 'original_animation_duration')
            
            self.debug_print("Fast animated scrambling complete!")
            
            # clear the history so the scramble cannot be undone
            if hasattr(self.renderer.rubiks_cube, 'move_history'):
                self.renderer.rubiks_cube.move_history.clear()
    
    # Idle shuffle shown behind the main menu before the first mode is picked
    AVG_HUMAN_MOVES_PER_SECOND = 2  # average casual cuber turn rate (speedcubers reach 5 to 10)
    MENU_SHUFFLE_TURN_DURATION = 0.7  # seconds per face turn
    MENU_SHUFFLE_PAUSE = 0.6  # seconds between turns

    def update_menu_idle_shuffle(self):
        """Slowly mix the solved cube with random turns while the main menu waits for a mode."""
        if self.renderer.is_animating:
            return
        now = time.time()
        if not getattr(self, '_menu_shuffle_active', False):
            # First call: the cube is still solved, give a moment before the first turn
            self._menu_shuffle_active = True
            self._menu_shuffle_saved_duration = self.renderer.animation_duration
            self._menu_shuffle_last_axis = None
            self._menu_shuffle_next_time = now + 1.5
            return
        if now < self._menu_shuffle_next_time:
            return

        import random
        axis = {'R': 'x', 'L': 'x', 'M': 'x', 'U': 'y', 'D': 'y', 'E': 'y', 'F': 'z', 'B': 'z', 'S': 'z'}
        faces = [f for f in axis if axis[f] != self._menu_shuffle_last_axis
                 and self.renderer.rubiks_cube.is_valid_move(f)]
        face = random.choice(faces)
        clockwise = random.random() < 0.5
        self._menu_shuffle_last_axis = axis[face]

        self.renderer.animation_duration = self.MENU_SHUFFLE_TURN_DURATION
        if self.renderer.start_face_animation(face, clockwise):
            self.renderer.pending_move = face if clockwise else face + "'"
        self._menu_shuffle_next_time = now + self.MENU_SHUFFLE_TURN_DURATION + self.MENU_SHUFFLE_PAUSE

    def stop_menu_idle_shuffle(self):
        """End the menu shuffle and restore the normal turn speed."""
        if not getattr(self, '_menu_shuffle_active', False):
            return
        self._menu_shuffle_active = False
        self.renderer.animation_duration = self._menu_shuffle_saved_duration

    def _scramble_sequence_for(self, difficulty, time_limit=None, move_limit=None, n=3):
        """Scramble moves of a mode on an n cube, None for Free Play. Limited Moves asks the solver, which can take a moment."""
        import random
        if difficulty == "freeplay":
            # Free play: the cube stays solved
            return None
        if difficulty == "easy":
            return self._random_scramble(5, n=n)
        if difficulty == "medium":
            return self._random_scramble(10, n=n)
        if difficulty == "hard":
            # Hard: random scramble of 30 to 70 moves
            return self._random_scramble(random.randint(30, 70), n=n)
        if difficulty == "limited_time":
            # Limited Time: the scramble's own inverse is a solution of the same length, so
            # capping its length to what an average human can turn in the time guarantees
            # the cube is solvable within the limit
            length = 15
            if time_limit is not None:
                length = max(1, min(length, int(time_limit * self.AVG_HUMAN_MOVES_PER_SECOND)))
            return self._random_scramble(length, n=n)
        if difficulty == "limited_moves":
            limit = move_limit or 15
            if n != 3:
                # The solver knows only the 3x3; undoing the scramble solves within its length
                return self._random_scramble(max(1, min(10, limit)), n=n)
            # Limited Moves: the solution the game proposes (G key) must fit in the limit, so the
            # scramble is checked against the solver. Short scrambles keep that check fast.
            sequence = self._scramble_solvable_within(limit, min(10, limit))
            if sequence is None:
                sequence = self._random_scramble(max(1, min(6, limit)), face_turns_only=True)
            return sequence
        return self._random_scramble(20, n=n)

    def scramble_cube_by_difficulty(self, difficulty, sequence=None):
        """Scrambles by difficulty. A given sequence (a multiplayer match's shared scramble) is applied at once instead of a new one."""
        self.sound_manager.play_random_cube_sound()
        
        game_mode_config = self.menu.get_game_mode_config(difficulty)
        
        # Drop any move still animating from the previous game, so it is not applied to the new cube
        self.renderer.is_animating = False
        self.renderer.pending_move = None
        self.renderer.animating_face = None
        self.renderer.animation_cubes = []
        self.scramble_queue = []

        # reset to a solved cube before any scrambling
        # A given sequence is a multiplayer match, always played on the 3x3.
        size = 3 if sequence is not None else self.cube_size_for(difficulty)
        self.renderer.rubiks_cube = RubiksCube(size)
        self.debug_print("Cube reset to solved state")
        
        # a new game starts with no hint opened and no undo at the move limit
        self.hint_used_this_game = False
        self.undo_at_limit = False

        self.time_limit = None
        self.move_limit = None
        self.game_over = False
        self.game_over_reason = None
        
        self.hint_banner_active = False
        self.hint_expanded = False
        self.hint_banner_alpha = 0.0
        self.hint_current_suggestion = None
        self.last_move_time = time.time()
        
        self.show_visual_hint = False
        self.visual_hint_face = None
        self.hint_moves_sequence = []
        self.hint_moves_completed = 0
        with self._solution_lock:
            self._cached_solution_moves = None
        
        # challenge limits depend on the game mode
        if "time_limit" in game_mode_config:
            self.time_limit = game_mode_config["time_limit"]
            self.debug_print(f"Time limit set to {self.time_limit} seconds")
        
        if "move_limit" in game_mode_config:
            self.move_limit = game_mode_config["move_limit"]
            self.debug_print(f"Move limit set to {self.move_limit} moves")
        
        if sequence is not None:
            self._start_scramble(list(sequence), instant=True)
        elif difficulty == "daily_cube":
            # Daily Cube: the same scramble for all players today
            self.animated_daily_scramble_cube(20)
            self.debug_print(f"Daily Cube mode: Using today's daily scramble!")
        elif difficulty == "roguelike":
            sequence = self.run_setup_cube()
            self.animated_scramble_cube(len(sequence), sequence)
        else:
            sequence = self._scramble_sequence_for(difficulty, self.time_limit, self.move_limit, size)
            if sequence:
                self.animated_scramble_cube(len(sequence), sequence)
            self.debug_print(f"{difficulty}: scramble with {len(sequence or [])} moves")

        # update cube colors and reset game state
        self.renderer.update_cube_colors()
        self.move_counter = 0
        self.start_time = None
        self.cube_solved = False
