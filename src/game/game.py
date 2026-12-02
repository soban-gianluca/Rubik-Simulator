import pygame
import sys
import time
import random
import threading
from OpenGL.GL import *
from OpenGL.GLU import *
from src.ui.menu import Menu
from src.rendering.renderer import Renderer
from src.rubiks_cube import RubiksCube
from src.managers.settings_manager import SettingsManager
from src.managers.sound_manager import SoundManager, MUSIC_FADE_MS
from src.ui.results_window import ResultsWindow
from src.mouse_interaction import MouseInteraction
from src.ui.game_menu_button import GameMenuButton
from src.rendering import display_manager
from src.ui import ui_style as ui
from src.managers.personal_best_manager import PersonalBestManager
from src.managers.achievements_manager import AchievementsManager
from src.managers.supabase_manager import get_supabase_manager
from src.managers.discord_presence import DiscordPresence
from utils.path_helper import resource_path
from src import solver
from src.game.hints import HintsMixin
from src.game.hud import HudMixin
from src.game.display import DisplayMixin
from src.game.moves import MovesMixin
from src.game.multiplayer import MultiplayerMixin
from src.game.run import RunMixin

""" Puts the application in the taskbar with a custom icon on Windows."""
import ctypes
myappid = 'mycompany.myproduct.subproduct.version'
ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)

class Game(HintsMixin, HudMixin, DisplayMixin, MovesMixin, MultiplayerMixin, RunMixin):
    def __init__(self, existing_screen=None):
        # Load settings
        self.settings = SettingsManager()
        self.show_fps = self.settings.settings.get("show_fps", False)

        # resolve the display mode, monitor and size against the connected monitors
        self.display_mode, self.display_index, size = display_manager.resolve(self.settings.settings)
        self.is_fullscreen = self.display_mode != "windowed"

        # reuse the loading screen's window (same OpenGL context)
        if existing_screen:
            self.screen = existing_screen
        else:
            self.screen = display_manager.open_window(self.display_mode, self.display_index, size,
                                                      hdr=self._hdr_wanted(self.display_index))
        self.width, self.height = self.screen.get_size()
        ui.set_screen(self.width, self.height)
        self.hdr_presenter = None
        self._setup_hdr()
        pygame.display.set_caption("Rubik's Cube Simulator")
        self.clock = pygame.time.Clock()
        
        # key repeat: 300 ms delay, 50 ms interval
        pygame.key.set_repeat(300, 50)
        
        self.playlist = [
            resource_path("utils/soundtrack/dark_bar.mp3"),
            resource_path("utils/soundtrack/lounge_layers.mp3"),
            resource_path("utils/soundtrack/midnight_simmetry.mp3"),
            resource_path("utils/soundtrack/the_fifth_color.mp3"),
            resource_path("utils/soundtrack/Botanica.mp3"),
            resource_path("utils/soundtrack/udineCentro.mp3"),
        ]
        self.current_song = random.randint(0, len(self.playlist) - 1)
        self.track_lengths = {}  # seconds, filled in the background; used to time the fade out
        self.music_fading_out = False
        threading.Thread(target=self._measure_track_lengths, daemon=True).start()
        self.MUSIC_END_EVENT = pygame.USEREVENT + 1
        self.MUSIC_RESTORE_EVENT = pygame.USEREVENT + 10
        
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            music_volume = self.settings.get_music_volume() / 100
            master_volume = self.settings.get_master_volume() / 100
            pygame.mixer.music.set_volume(music_volume * master_volume)
            pygame.mixer.music.set_endevent(self.MUSIC_END_EVENT)
            pygame.mixer.music.load(self.playlist[self.current_song])
            pygame.mixer.music.play(fade_ms=MUSIC_FADE_MS)
        except Exception as e:
            print(f"Background music error: {e}")
    
        try:
            icon = pygame.image.load(resource_path("utils/rubiksCube_Icon.ico"))
            pygame.display.set_icon(icon)
        except:
            print("Icon not found")

        self.renderer = Renderer(self.width, self.height)
        self.apply_graphics_settings()
        
        self.renderer.rotation_y = -45  # azimuth, degrees
        self.renderer.rotation_x = 35  # elevation, degrees
        
        self.sound_manager = SoundManager()
        
        self.sound_manager.load_volumes_from_settings(self.settings)
        
        self.sound_manager.load_volumes_from_settings(self.settings)
        
        self.mouse_interaction = MouseInteraction(self.renderer)
        self.mouse_interaction.set_game_reference(self)
        
        self.menu = Menu(self.width, self.height)
        self.menu.set_game_instance(self)
        
        self.personal_best_manager = PersonalBestManager()
        
        self.achievements_manager = AchievementsManager()
        # The saved skin was applied before achievements were loaded: check it is still unlocked
        self.renderer.set_skin(self.equipped_skin_id())
        # The menu's idle cube already has the picked size
        self.renderer.rubiks_cube = RubiksCube(self.equipped_cube_size())
        self.renderer.update_cube_colors()

        self.supabase_manager = get_supabase_manager()
        
        self.personal_best_manager.set_supabase_manager(self.supabase_manager)
        self.personal_best_manager.set_user_manager(self.menu.user_manager)
        
        self.menu.supabase_manager = self.supabase_manager
        
        self.menu.personal_best_manager = self.personal_best_manager
        
        self.menu.achievements_manager = self.achievements_manager
        
        self.menu.sound_manager.load_volumes_from_settings(self.settings)
        
        default_difficulty = self.menu.get_selected_difficulty()
        self.set_auto_rotation_by_difficulty(default_difficulty)
        
        self.menu.toggle()
        
        self.results_window = ResultsWindow(self.width, self.height)
        self.results_window.set_game_callback(self.handle_results_callback)
        self.results_window.set_sound_manager(self.sound_manager)
        self.results_window.set_personal_best_manager(self.personal_best_manager)
        self.results_window.set_achievements_manager(self.achievements_manager)
        
        self.menu_button = GameMenuButton(self.width, self.height)
        self.menu_button.set_game_callback(self.handle_overlay_callback)
        
        self.init_multiplayer()
        self.init_run()
        self.discord = DiscordPresence()

        self.running = True
        self.auto_rotate = False
        self.game_started = False
        self.new_game_requested = False  # the player explicitly asked for a new game
        self.difficulty_change_count = 0  # times the difficulty changed this session
        
        self.mouse_rotating = False
        self.mouse_cube_moving = False
        self.prev_mouse_x = 0
        self.prev_mouse_y = 0
        self.rotation_sensitivity = 0.5
        self.vertical_sensitivity = 0.5
        self.debug_mode = False
        self.auto_rotation_speed = 0.2
        self.manual_rotation_speed = 180.0  # degrees per second
        
        self.move_counter = 0
        self.start_time = None
        self.cube_solved = False
        
        self.time_limit = None  # seconds, limited time mode
        self.move_limit = None  # moves, limited moves mode
        self.game_over = False  # a limit was reached
        self.game_over_reason = None  # "time_up" or "moves_exceeded"
        
        # cooldown against duplicate triggers from key repeat
        self.solver_last_called = 0
        self.solver_cooldown = 0.5  # seconds
        self.solver_is_running = False  # blocks concurrent solver calls
        
        self.banner_active = False
        self.banner_text = ""
        self.banner_start_time = 0
        self.banner_duration = 5.0  # seconds
        self.banner_fade_duration = 0.2  # seconds
        self.banner_alpha = 0.0

        # shown one at a time, each after a short delay
        self._achievement_notifications = []  # list of {id: str, ready_at: float}
        self._achievement_notification_active = False
        self._achievement_notification_id = None
        self._achievement_notification_start_time = 0.0
        self._achievement_notification_total_duration = 5.0
        self._achievement_notification_fade_duration = 0.25
        self._achievement_notification_alpha = 0.0
        self._achievement_icon_cache = {}  # (achievement_id, size) -> pygame.Surface or None
        
        self.last_move_time = time.time()
        self.hint_inactivity_threshold = 30.0  # seconds of inactivity before a hint shows
        self.hint_banner_active = False
        self.hint_expanded = False  # expanded hint popup is visible
        self.hint_banner_alpha = 0.0
        self.hint_banner_fade_in_time = 0.3
        self.hint_banner_start_time = 0
        self.hint_current_suggestion = None  # current hint suggestion
        self.hint_banner_rect = None  # rect for click detection
        self.hint_close_rect = None  # rect for close button detection
        self.hints_enabled = self.settings.get_hints_enabled()
        
        self.show_visual_hint = False
        self.visual_hint_face = None  # face to highlight (R, L, U, D, F, B)
        self.visual_hint_clockwise = True
        self.visual_hint_pulse_time = 0
        self.hint_moves_sequence = []  # hint move sequence
        self.hint_moves_completed = 0  # hint moves completed so far
        
        # cached solution, so hints do not recompute it
        self._cached_solution_moves = None
        self._solution_computing = False
        self._solution_lock = threading.Lock()
        solver.start()  # the hint solver's process loads its tables while the player starts

        self.hint_used_this_game = False
        self.undo_at_limit = False  # undid a move after reaching the Limited Moves limit
        self._last_mode = None
        self.session_start = time.time()
        self._session_minutes = 0

        self._load_hint_icons()
         
        print("\nMovement Controls:")
        print("  Ctrl + B: Debug mode")
        print("  G: Get all hints")
        print("  Z: Undo last move")
        print("  X: Scramble cube (freeplay mode only)")

    def set_auto_rotation_by_difficulty(self, difficulty):
        # disabled for every difficulty, freeplay included
        self.auto_rotate = False

    def request_new_game(self):
        self.new_game_requested = True
        self.game_started = False
        self.move_counter = 0
        self.start_time = None
        self.cube_solved = False
        
        self.time_limit = None
        self.move_limit = None
        self.game_over = False
        self.game_over_reason = None
        
        self.hint_banner_active = False
        self.hint_expanded = False
        self.hint_banner_alpha = 0.0
        self.hint_current_suggestion = None
        self.show_visual_hint = False
        self.visual_hint_face = None
        self.hint_moves_sequence = []
        self.hint_moves_completed = 0
        self.last_move_time = time.time()
        with self._solution_lock:
            self._cached_solution_moves = None
        
        current_difficulty = self.menu.get_selected_difficulty()
        game_mode_config = self.menu.get_game_mode_config(current_difficulty)
        
        if "time_limit" in game_mode_config:
            self.time_limit = game_mode_config["time_limit"]
            self.debug_print(f"Time limit set to {self.time_limit} seconds")
        
        if "move_limit" in game_mode_config:
            self.move_limit = game_mode_config["move_limit"]
            self.debug_print(f"Move limit set to {self.move_limit} moves")

    def increment_difficulty_change_count(self):
        self.difficulty_change_count += 1
        self.debug_print(f"Difficulty change count: {self.difficulty_change_count}")
        mode = self.menu.get_selected_difficulty()
        if mode != self._last_mode:
            first_pick = self._last_mode is None  # the first mode of the session is not a switch
            self._last_mode = mode
            if not first_pick:
                self.enqueue_achievement_notifications(self.achievements_manager.record_mode_switch())

    def get_difficulty_change_count(self):
        return self.difficulty_change_count

    def has_game_progress(self):
        return self.move_counter > 0 or self.start_time is not None

    def _measure_track_lengths(self):
        """Decodes each track once to get its length, since pygame.mixer.music cannot report it."""
        for path in self.playlist:
            try:
                self.track_lengths[path] = pygame.mixer.Sound(path).get_length()
            except Exception as e:
                print(f"Could not measure {path}: {e}")

    def update_track_fade_out(self):
        """Fades the current track out; the end event then starts the next one."""
        if self.music_fading_out or not pygame.mixer.get_init() or not pygame.mixer.music.get_busy():
            return
        length = self.track_lengths.get(self.playlist[self.current_song])
        if length and pygame.mixer.music.get_pos() >= length * 1000 - MUSIC_FADE_MS:
            pygame.mixer.music.fadeout(MUSIC_FADE_MS)
            self.music_fading_out = True

    def debug_print(self, message):
        if self.debug_mode:
            print(message)

    def handle_events(self):
        events = []
        for event in pygame.event.get():
            events.append(event)
            
            if event.type == pygame.QUIT:
                self.running = False
                
            elif event.type == self.MUSIC_END_EVENT:
                # random song, never the one that just played
                others = [i for i in range(len(self.playlist)) if i != self.current_song]
                self.current_song = random.choice(others) if others else self.current_song
                self.debug_print(f"Playing random song: {self.playlist[self.current_song]}")

                try:
                    pygame.mixer.music.load(self.playlist[self.current_song])
                    pygame.mixer.music.play(fade_ms=MUSIC_FADE_MS)
                    self.music_fading_out = False
                except Exception as e:
                    self.debug_print(f"Music error: {e}")
            
            elif event.type == self.MUSIC_RESTORE_EVENT:
                if hasattr(self, 'sound_manager'):
                    self.sound_manager.restore_music_volume()
                # cancel the timer so the event does not repeat
                pygame.time.set_timer(self.MUSIC_RESTORE_EVENT, 0)
            
            # F11 works everywhere: menu, results and in game
            elif event.type == pygame.KEYDOWN and event.key == pygame.K_F11:
                self.toggle_fullscreen()

            # Open dialogs and the player action menu are modal: they take every input first
            elif self.popup_active():
                self.handle_popup_event(event)
                events.pop()  # the results window does not get it either

            # The lobby chat: while it is open it takes the keyboard
            elif self.handle_chat_event(event):
                events.pop()

            # The achievement toast is on top of everything: a click opens the achievements page
            elif (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
                  and self.achievement_toast_at(event.pos)):
                events.pop()  # the results window does not get it either
                self.open_achievements_from_toast()

            # the menu gets events first so its text inputs receive keyboard input
            elif self.menu.is_active():
                if self.menu.handle_event(event):
                    continue
                # the menu ignores input while it animates closed, so ESC reopens it instead of being swallowed
                if (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE
                        and self.menu.is_animating and not self.menu.is_opening
                        and not self.results_window.active
                        and self.difficulty_change_count >= 1):
                    self.menu.toggle()
                    self.debug_print("Menu: reopened during close animation")
                
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    # ESC does not close the results window; the player must pick an option
                    if not self.results_window.active:
                        # ESC toggles the menu only after the difficulty was changed once
                        if self.difficulty_change_count >= 1:
                            menu_was_active = self.menu.is_active()
                            self.menu.toggle()
                            if menu_was_active:
                                pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_ARROW)
                                self.last_move_time = time.time()
                            self.debug_print(f"Menu: {'ON' if self.menu.is_active() else 'OFF'}")
                        else:
                            # ESC is disabled while difficulty_change_count is 0 (no banner shown)
                            self.debug_print("ESC disabled: Select a difficulty first")
                elif not self.menu.is_active() and not self.results_window.active and event.key == pygame.K_SPACE:
                    self.auto_rotate = not self.auto_rotate
                    self.debug_print(f"Auto-rotate: {'ON' if self.auto_rotate else 'OFF'}")
                elif not self.menu.is_active() and not self.results_window.active and event.key == pygame.K_b and event.mod & pygame.KMOD_CTRL:
                    self.debug_mode = not self.debug_mode
                    self.debug_print(f"Debug mode: {'ON' if self.debug_mode else 'OFF'}")
                elif not self.menu.is_active() and not self.results_window.active and event.key == pygame.K_t:
                    self.renderer.rotation_x = 0
                    self.renderer.rotation_y = 0
                    self.debug_print("Rotation reset")

                elif not self.menu.is_active() and not self.results_window.active and not (hasattr(self, 'is_scrambling') and self.is_scrambling):
                    if event.key == pygame.K_r:
                        if event.mod & pygame.KMOD_SHIFT:
                            self.execute_cube_move("R'")
                        else:
                            self.execute_cube_move('R')
                    elif event.key == pygame.K_l:
                        if event.mod & pygame.KMOD_SHIFT:
                            self.execute_cube_move("L'")
                        else:
                            self.execute_cube_move('L')
                    elif event.key == pygame.K_u:
                        if event.mod & pygame.KMOD_SHIFT:
                            self.execute_cube_move("U'")
                        else:
                            self.execute_cube_move('U')
                    elif event.key == pygame.K_d:
                        if event.mod & pygame.KMOD_SHIFT:
                            self.execute_cube_move("D'")
                        else:
                            self.execute_cube_move('D')
                    elif event.key == pygame.K_f:
                        if event.mod & pygame.KMOD_SHIFT:
                            self.execute_cube_move("F'")
                        else:
                            self.execute_cube_move('F')
                    elif event.key == pygame.K_b:
                        if event.mod & pygame.KMOD_SHIFT:
                            self.execute_cube_move("B'")
                        else:
                            self.execute_cube_move('B')
                    elif event.key == pygame.K_m:
                        if event.mod & pygame.KMOD_SHIFT:
                            self.execute_cube_move("M'")
                        else:
                            self.execute_cube_move('M')
                    elif event.key == pygame.K_e:
                        if event.mod & pygame.KMOD_SHIFT:
                            self.execute_cube_move("E'")
                        else:
                            self.execute_cube_move('E')
                    elif event.key == pygame.K_s:
                        if event.mod & pygame.KMOD_SHIFT:
                            self.execute_cube_move("S'")
                        else:
                            self.execute_cube_move('S')
                    elif event.key == pygame.K_z:
                        self.undo_move()
                    elif event.key == pygame.K_x:
                        # scrambling only in freeplay
                        current_difficulty = self.menu.get_selected_difficulty()
                        if current_difficulty == "freeplay":
                            self.scramble_cube()
                        else:
                            self.show_banner("Scrambling is only available in Free Play")
                    elif event.key == pygame.K_g and self.in_run():
                        self.run_use_peek()
                    elif event.key == pygame.K_q and self.in_run():
                        self.run_use_freeze()
                    elif event.key == pygame.K_g and self.mp.in_match():
                        self.show_banner("Hints are off in multiplayer")
                    elif event.key == pygame.K_g and self.renderer.rubiks_cube.n != 3:
                        self.show_banner("Hints are only available on the 3x3 cube")
                    elif event.key == pygame.K_g:
                        # the solver is rate-limited and runs one call at a time
                        if not self.solver_is_running:
                            current_time = time.time()
                            if current_time - self.solver_last_called >= self.solver_cooldown:
                                self.hint_used_this_game = True
                                self.solver_last_called = current_time
                                # the solver runs in a background thread
                                solver_thread = threading.Thread(target=self.suggest_next_move_threaded, daemon=True)
                                solver_thread.start()

            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                # left click: hint system first, then the menu button, else cube moves
                if self.handle_hint_click(event.pos):
                    continue
                if not self.results_window.active and self.menu_button.handle_click(event.pos):
                    continue
                if not self.menu.is_active() and not self.results_window.active and self.mp_scoreboard_click(event.pos):
                    continue
                # cube moves only outside the menu and results
                if not self.menu.is_active() and not self.results_window.active:
                    self.mouse_cube_moving = True
                    self.mouse_interaction.start_drag(event.pos)
                    self.auto_rotate = False
                    self.debug_print(f"Mouse cube interaction started at {event.pos}")

            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
                # other mouse interaction only outside the menu and results
                if not self.menu.is_active() and not self.results_window.active:
                    # right mouse button rotates the camera
                    self.mouse_rotating = True
                    self.renderer.begin_camera_drag()
                    self.prev_mouse_x, self.prev_mouse_y = event.pos
                    self.auto_rotate = False
                    self.debug_print(f"Mouse rotation started at {event.pos}")

            elif not self.menu.is_active() and not self.results_window.active and event.type == pygame.MOUSEBUTTONDOWN:
                if event.button == 1:  # left mouse button makes cube moves
                    self.mouse_cube_moving = True
                    self.mouse_interaction.start_drag(event.pos)
                    self.auto_rotate = False
                    self.debug_print(f"Mouse cube interaction started at {event.pos}")
                    
            elif event.type == pygame.MOUSEBUTTONUP:
                if event.button == 3 and not self.menu.is_active() and not self.results_window.active:
                    self.mouse_rotating = False
                    self.debug_print("Mouse rotation ended")
                elif event.button == 1 and not self.menu.is_active() and not self.results_window.active:
                    self.mouse_cube_moving = False
                    self.mouse_interaction.end_drag()
                    self.debug_print("Mouse cube interaction ended")
                
            elif not self.menu.is_active() and not self.results_window.active and event.type == pygame.MOUSEMOTION:
                if self.mouse_rotating:
                    current_x, current_y = event.pos
                    dx = current_x - self.prev_mouse_x
                    dy = current_y - self.prev_mouse_y
                    
                    horizontal_rotation = dx * self.rotation_sensitivity
                    vertical_rotation = dy * self.vertical_sensitivity
                    
                    self.renderer.rotate_camera(
                        azimuth=horizontal_rotation, 
                        elevation=vertical_rotation,
                        drag=True
                    )
                    
                    self.debug_print(f"Rotating camera: dx={dx}, dy={dy}")
                    
                    self.prev_mouse_x = current_x
                    self.prev_mouse_y = current_y
                
                elif self.mouse_cube_moving:
                    detected_move = self.mouse_interaction.update_drag(event.pos)
                    if detected_move:
                        self.debug_print(f"Revolutionary move detected: {detected_move}")
                        debug_info = self.mouse_interaction.get_debug_info()
                        self.debug_print(f"   Face: {debug_info['detected_face']}, Zone: {debug_info['detected_zone']}")
                        self.execute_cube_move(detected_move)
                    # an invalid move is rejected by the can_make_move check in execute_cube_move
                
                # hover detection while idle
                else:
                    self.mouse_interaction.update_hover(event.pos)
                    if self.debug_mode:
                        debug_info = self.mouse_interaction.get_debug_info()
                        if debug_info['hovered_face'] and debug_info['hovered_zone']:
                            zone_type = debug_info['zone_type']
                            self.debug_print(f"Hovering: {debug_info['hovered_face']} face, {debug_info['hovered_zone']} ({zone_type})")
        
        if self.results_window.active:
            self.results_window.handle_events(events)

    def update_discord_presence(self):
        """Tell Discord what is being played: the mode while solving, otherwise where the player is."""
        modes = self.menu.game_modes
        if self.mp.in_match():
            self.discord.set("Multiplayer match", modes.get(self.mp.mode, {}).get("name"))
        elif self.mp.in_lobby():
            self.discord.set("In a multiplayer lobby")
        elif self.menu.is_active():
            self.discord.set("In the menu")
        else:
            mode = modes.get(self.menu.get_selected_difficulty(), {}).get("name", "Free Play")
            size = self.renderer.rubiks_cube.n
            self.discord.set(mode, f"Solving a {size}x{size} cube")

    def update(self):
        # Network events first: they can start a match or open popups this frame
        self.update_multiplayer()

        if hasattr(self, 'menu'):
            self.menu.update()
        
        if hasattr(self, 'results_window'):
            was_active = self.results_window.active
            self.results_window.update()
            if was_active != self.results_window.active:
                self.debug_print(f"Results window state changed: {was_active} -> {self.results_window.active}")
            
        if hasattr(self, 'sound_manager'):
            self.sound_manager.update_music_fade()
        self.update_track_fade_out()
        
        mouse_pos = pygame.mouse.get_pos()
        scoreboard_hover = (not self.menu.is_active() and not self.results_window.active
                            and self.mp.in_lobby() and self.mp_hover(mouse_pos))
        if self.dialog.active:
            self.dialog.update_cursor(mouse_pos)
        elif self.action_menu.active:
            self.action_menu.update_cursor(mouse_pos)
        elif self.chat.input_rect and self.chat.input_rect.collidepoint(mouse_pos):
            pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_IBEAM)
        elif self.achievement_toast_at(mouse_pos):
            pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND)
        elif hasattr(self, 'menu') and self.menu.is_active():
            self.menu.update_cursor(mouse_pos)
        elif hasattr(self, 'results_window') and self.results_window.active:
            self.results_window.update_cursor(mouse_pos)
        elif getattr(self, 'mouse_rotating', False):
            # grab cursor while rotating the camera
            pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_SIZEALL)
        else:
            if hasattr(self, 'menu_button'):
                hover_changed = self.menu_button.update_hover(mouse_pos)
                if self.menu_button.is_hovering_menu or scoreboard_hover:
                    pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND)
                # the close button takes priority over the banner
                elif (self.hint_banner_active and hasattr(self, 'hint_banner_close_rect') and 
                      self.hint_banner_close_rect.collidepoint(mouse_pos)):
                    pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND)
                elif (self.hint_banner_active and self.hint_banner_rect and 
                      self.hint_banner_rect.collidepoint(mouse_pos)):
                    pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND)
                elif (self.hint_expanded and self.hint_close_rect and 
                      self.hint_close_rect.collidepoint(mouse_pos)):
                    pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND)
                else:
                    pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_ARROW)
            else:
                pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_ARROW)
        
        # A freeze card holds the clock still
        self.update_run()

        self.update_discord_presence()
        self.update_banner()

        self.update_achievement_notifications()
        
        # Update hint system (no hints in multiplayer races; the solver knows only the 3x3)
        if not self.mp.in_match() and self.renderer.rubiks_cube.n == 3:
            self.update_hint_system()
        
        self.update_animated_scramble()

        # Session length, for the Marathon Session achievement (checked once a minute)
        minutes = int((time.time() - self.session_start) // 60)
        if minutes != self._session_minutes:
            self._session_minutes = minutes
            self.enqueue_achievement_notifications(self.achievements_manager.record_session(minutes))

        # time limit check, only for modes that have one
        current_difficulty = self.menu.get_selected_difficulty()
        game_mode_config = self.menu.get_game_mode_config(current_difficulty)
        
        if (self.time_limit is not None and 
            self.start_time is not None and 
            not self.cube_solved and 
            game_mode_config.get("timer_enabled", True) and
            ("time_limit" in game_mode_config or self.in_run())):
            elapsed_time = time.time() - self.start_time
            if elapsed_time >= self.time_limit:
                if not self.game_over:
                    self.game_over = True
                    self.game_over_reason = "time_up"
                    self.show_banner("Time's up")
                    if self.mp.in_match():
                        self.mp_finish("failed")
                    elif self.in_run():
                        self.run_failed(elapsed_time)
                    else:
                        self.results_window.show_game_over(
                            self.move_counter,
                            elapsed_time,
                            "time_up",
                            self.menu.get_selected_difficulty(),
                            self.renderer.rubiks_cube.n
                        )
                    
        # move limit check, only for modes that have one
        if (self.move_limit is not None and 
            self.start_time is not None and 
            not self.cube_solved and 
            not self.game_over and
            self.move_counter >= self.move_limit and
            "move_limit" in game_mode_config and
            not (hasattr(self.renderer, 'is_animating') and self.renderer.is_animating)):  # not checked during animation
            
            # pending moves may have been executed, so check the cube is still unsolved
            if not self.renderer.rubiks_cube.is_solved():
                self.game_over = True
                self.game_over_reason = "moves_exceeded"
                self.show_banner("Out of moves")
                if self.mp.in_match():
                    self.mp_finish("failed")
                else:
                    solve_time = time.time() - self.start_time
                    self.results_window.show_game_over(
                        self.move_counter,
                        solve_time,
                        "moves_exceeded",
                        self.menu.get_selected_difficulty(),
                        self.renderer.rubiks_cube.n
                    )
        
        # the game starts when the menu closes for the first time or a new game is requested
        if not self.menu.is_active():
            if not self.game_started or self.new_game_requested:
                self.game_started = True
                difficulty = self.menu.get_selected_difficulty()
                self.debug_print(f"Game starting with difficulty: {difficulty}")
                
                self.set_auto_rotation_by_difficulty(difficulty)
                
                # The menu's idle shuffle ends here; the scramble below resets the cube
                self.stop_menu_idle_shuffle()

                # scramble only on a new game request or the very first start
                if self.new_game_requested or not hasattr(self, '_ever_started'):
                    if not hasattr(self, '_ever_started'):
                        # The menu turntable moved the camera; start from the default view
                        self.renderer.rotation_y = -45
                        self.renderer.rotation_x = 35
                    self.scramble_cube_by_difficulty(difficulty)
                    self._ever_started = True
                
                self.new_game_requested = False
                
        if hasattr(self, 'menu') and self.menu.resolution_changed():
            try:
                # Reset first: the menu is rebuilt while the display changes
                self.menu.reset_resolution_changed()
                mode, display_index, size, hdr = self.menu.get_display_request()
                same_size = mode == "borderless" or tuple(size) == (self.width, self.height)
                same_hdr = bool(hdr) == bool(self.settings.settings.get("hdr_enabled", False))
                if (mode, display_index) != (self.display_mode, self.display_index) or not same_size or not same_hdr:
                    self.apply_display(mode, display_index, size, hdr)
                
                # volume uses both music_volume and master_volume
                music_volume = self.settings.get_audio_volume("music_volume") / 100
                master_volume = self.settings.get_audio_volume("master_volume") / 100
                if pygame.mixer.music.get_busy():
                    pygame.mixer.music.set_volume(music_volume * master_volume)
                
                self.menu.reset_resolution_changed()
            except Exception as e:
                self.debug_print(f"Error during resolution change: {e}")
                # reset even on error to avoid repeated attempts
                self.menu.reset_resolution_changed()

        if not self.menu.is_active() and self.auto_rotate:
            self.renderer.rotate_camera(azimuth=self.auto_rotation_speed, elevation=0)
        elif self.menu.is_active() and self.difficulty_change_count == 0:
            # Slow turntable behind the main menu before the first game
            dt = self.clock.get_time() / 1000.0
            self.renderer.rotate_camera(azimuth=12.0 * min(dt, 0.1), elevation=0)
            # ...while the solved cube slowly mixes itself
            self.update_menu_idle_shuffle()
        
        # Frame-rate independent keyboard controls for camera rotation (not while typing in the chat)
        if not self.menu.is_active() and not self.results_window.active and not self.chat.active:
            dt = self.clock.get_time() / 1000.0
            keys = pygame.key.get_pressed()
            rotation_amount = self.manual_rotation_speed * dt  # degrees per frame
            
            if keys[pygame.K_LEFT]:
                self.renderer.rotate_camera(azimuth=-rotation_amount)
                self.auto_rotate = False
            if keys[pygame.K_RIGHT]:
                self.renderer.rotate_camera(azimuth=rotation_amount)
                self.auto_rotate = False
            if keys[pygame.K_UP]:
                self.renderer.rotate_camera(elevation=-rotation_amount)
                self.auto_rotate = False
            if keys[pygame.K_DOWN]:
                self.renderer.rotate_camera(elevation=rotation_amount)
                self.auto_rotate = False
        
        if hasattr(self.renderer, 'is_animating'):
            if not hasattr(self.renderer, '_last_animation_state'):
                self.renderer._last_animation_state = self.renderer.is_animating
            
            if self.renderer._last_animation_state and not self.renderer.is_animating:
                # the move is already executed in the renderer, so check if it solved the cube
                cube_is_solved = self.renderer.rubiks_cube.is_solved()
                
                # Scramble moves can pass through the solved state; only the player's own moves count
                player_solved = not getattr(self, 'is_scrambling', False) and self.start_time is not None
                if cube_is_solved and not self.cube_solved and player_solved:
                    # the difficulty decides whether results are shown
                    current_difficulty = self.menu.get_selected_difficulty()
                    
                    if self.mp.in_match():
                        # Multiplayer: report the solve; the standings come when everyone is done
                        self.cube_solved = True
                        self.mp_finish("solved")
                    elif current_difficulty == "roguelike":
                        self.cube_solved = True
                        self.run_cube_solved(time.time() - self.start_time)
                    # win messages only outside freeplay
                    elif current_difficulty != "freeplay":
                        self.cube_solved = True
                        solve_time = time.time() - self.start_time if self.start_time else 0
                        tps = self.move_counter / solve_time if solve_time > 0 else 0

                        self.debug_print(f"Cube solved within time/move limits!")

                        # no in-game banner, the results window handles it
                        # the print is kept for debugging
                        print("CUBE SOLVED!")

                        context = {"hint_used": self.hint_used_this_game, "time_limit": self.time_limit,
                                   "move_limit": self.move_limit, "undo_at_limit": self.undo_at_limit,
                                   "cube_size": self.renderer.rubiks_cube.n}
                        self.results_window.show_results(self.move_counter, solve_time, tps, current_difficulty,
                                                         context)

                        try:
                            unlocked = []
                            if hasattr(self.results_window, 'results_data') and self.results_window.results_data:
                                unlocked = self.results_window.results_data.get('newly_unlocked_achievements', []) or []
                            if unlocked:
                                self.enqueue_achievement_notifications(unlocked, delay_seconds=0.0)
                        except Exception:
                            pass
            
            self.renderer._last_animation_state = self.renderer.is_animating
    
    def render(self):
        # With HDR output the frame is drawn offscreen and converted when presenting
        if self.hdr_presenter:
            self.hdr_presenter.begin()

        # the debug callback combines mouse interaction debug and the visual hint
        def combined_callback():
            if self.debug_mode:
                self.mouse_interaction.render_debug_faces()
            
            if self.show_visual_hint and self.visual_hint_face:
                self.renderer.render_visual_hint(
                    self.visual_hint_face, 
                    self.visual_hint_clockwise, 
                    self.visual_hint_pulse_time
                )
        
        # Behind the main menu, shift the view so the cube sits in the free area right of the panel
        target_shift = 0.0
        if self.menu.is_active() and self.menu.current_menu is self.menu.main_menu:
            target_shift = (self.menu.L.panel_w / self.width) * self.menu.get_current_alpha()
        dt = min(0.1, self.clock.get_time() / 1000.0)
        shift = getattr(self, '_lens_shift', 0.0)
        shift += (target_shift - shift) * min(1.0, dt * 12.0)
        self._lens_shift = 0.0 if abs(shift) < 0.0005 else shift

        if self._lens_shift:
            glMatrixMode(GL_PROJECTION)
            glPushMatrix()
            glLoadIdentity()
            glTranslatef(self._lens_shift, 0.0, 0.0)
            gluPerspective(getattr(self.renderer, 'fov', 45), self.width / self.height, 0.1, 50.0)
            glMatrixMode(GL_MODELVIEW)

        # Render 3D cube with combined callback, through the anti-aliasing buffer
        offscreen = self.scene_target.begin(self.width, self.height)
        self.renderer.viewport_size = self.scene_target.scene_size if offscreen else (self.width, self.height)
        self.renderer.render_frame(debug_callback=combined_callback)
        self.scene_target.end()

        if self._lens_shift:
            glMatrixMode(GL_PROJECTION)
            glPopMatrix()
            glMatrixMode(GL_MODELVIEW)
        
        # tells the menu the game has rendered, for its blur background capture
        if hasattr(self, 'menu') and not self.menu.game_rendered:
            self.menu.notify_game_rendered()
        
        # switch to 2D orthographic projection
        glMatrixMode(GL_PROJECTION)
        glPushMatrix()
        glLoadIdentity()
        glOrtho(0, self.width, self.height, 0, -1, 1)
        
        glMatrixMode(GL_MODELVIEW)
        glPushMatrix()
        glLoadIdentity()
        
        # no depth test for 2D
        glDisable(GL_DEPTH_TEST)
        glDisable(GL_LIGHTING)
        
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)
        
        # HUD fades out while the menu is open
        menu_alpha = self.menu.get_current_alpha()
        hud_alpha = 1.0 - menu_alpha
        if hud_alpha > 0.01 and not self.results_window.active:
            if self.show_fps:
                self._render_fps_counter(hud_alpha)
            self._render_game_stats(hud_alpha)
            if self.mp.in_lobby():
                self._render_mp_scoreboard(hud_alpha)
                self._render_mp_countdown()

        if (self.hint_banner_active or self.hint_expanded) and not self.menu.is_active():
            self._render_hint_system()

        if menu_alpha > 0.0:
            overlay = self._get_overlay_surface()
            for surface, alpha, offset, changed in self.menu.layers(overlay):
                # The old page of a page change is a still image with its own texture
                texture = "_overlay_tex" if surface is overlay else "_snapshot_tex"
                self._draw_overlay(surface, alpha, offset, texture, upload=changed)

        elif self.results_window.active:
            overlay = self._get_overlay_surface()
            self.results_window.render_to_surface(overlay)
            self._draw_overlay(overlay, 1.0)

        # Lobby chat, over the game, the results and the lobby page
        self._render_chat()

        # Notification banner, above the menu so lobby events show there too
        if self.banner_active:
            self._render_banner_opengl()

        # achievement notifications are drawn last, on top of everything
        if self._achievement_notification_active:
            self._render_achievement_notification_opengl()

        if not self.menu.is_active() and not self.results_window.active:
            button = self.menu_button
            surf = button.menu_button_surface_hover if button.is_hovering_menu else button.menu_button_surface
            self._blit_gl(surf, button.menu_button_rect.x, button.menu_button_rect.y)

        # Dialogs and the player action menu over everything
        if self.popup_active():
            overlay = self._get_overlay_surface()
            self.dialog.render_to_surface(overlay)
            self.action_menu.render_to_surface(overlay)
            self._draw_overlay(overlay, 1.0, texture="_popup_tex")

        glDisable(GL_BLEND)
        glEnable(GL_DEPTH_TEST)
        glEnable(GL_LIGHTING)
        
        glPopMatrix()
        glMatrixMode(GL_PROJECTION)
        glPopMatrix()
        glMatrixMode(GL_MODELVIEW)
        
        pygame.display.set_caption("Rubik's Cube Simulator")

        if self.hdr_presenter:
            self.hdr_presenter.end()
        pygame.display.flip()
    
    def handle_results_callback(self, action):
        if action == 'play_again':
            # scramble for a new game with the current difficulty
            current_difficulty = self.menu.get_selected_difficulty()
            self.scramble_cube_by_difficulty(current_difficulty)
        elif action == 'main_menu':
            # opens the main menu, not the mode screen
            if not self.menu.is_active():
                self.menu.toggle()
        elif action == 'mp_lobby':
            if not self.menu.is_active():
                self.menu.toggle()
            self.menu.open_multiplayer(silent=True)
        # 'continue_playing' just closes the results window
    
    def handle_overlay_callback(self, action):
        if action == 'toggle_menu':
            if self.menu.is_active():
                self.menu.toggle()
                self.last_move_time = time.time()
            else:
                self.menu.toggle()  # opens on the main menu

    def run(self):
        while self.running:
            self.handle_events()
            self.update()
            self.render()
            key = "fps_limit_menu" if self.menu.is_active() else "fps_limit_game"
            self.clock.tick(int(self.settings.settings.get(key, 60 if key == "fps_limit_menu" else 0) or 0))

        # Before exiting, save settings (borderless keeps the last window size)
        if self.display_mode != "borderless":
            self.settings.settings["resolution"] = {"width": self.width, "height": self.height}
        self.settings.settings["display_mode"] = self.display_mode
        self.settings.settings["display_index"] = self.display_index
        self.settings.settings["fullscreen"] = self.is_fullscreen
        self.settings.settings["show_fps"] = self.show_fps
        self.settings.settings["volume"] = int(pygame.mixer.music.get_volume() * 100)
        self.settings.save_settings()
        
        self.mp.leave(silent=True)  # the others see the leave at once instead of a dropped connection
        self.discord.close()
        self.renderer.close()
        solver.shutdown()
        pygame.quit()
        sys.exit()
