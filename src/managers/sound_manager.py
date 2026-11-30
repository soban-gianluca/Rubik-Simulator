import os
import pygame
import time
import random
from utils.path_helper import resource_path

# Base gain of each sound before the volume settings. The cube move files are mastered
# much quieter than the rest (about 10 dB), so they play at full gain to stay level
# with the menu sounds.
MENU_GAINS = {"menu_open": 0.5, "menu_select": 0.3, "menu_apply": 0.4}
EFFECT_GAINS = {"winning": 0.7, "fail": 0.35, "hint": 0.4, "achievement": 0.6}
CUBE_GAIN = 1.0
MUSIC_FADE_MS = 3000  # fade in at the start of every track, fade out before its end


class SoundManager:
    
    def __init__(self):
        self.sounds = {}
        self.is_enabled = True
        self.last_play_time = {}  # last play time of each sound
        self.min_interval = 0.1
        
        # Volume settings (0.0 to 1.0)
        self.master_volume = 1.0
        self.music_volume = 1.0
        self.effects_volume = 1.0
        self.menu_volume = 1.0
        
        self.original_music_volume = None
        self.is_music_ducked = False
        self.duck_volume_ratio = 0.3  # reduce music to 30% when ducking
        self.duck_fade_duration = 200  # milliseconds
        
        self.is_fading_in = False
        self.fade_start_time = None
        self.fade_in_duration = 2.0  # seconds
        self.fade_target_volume = None
        
        # the mixer may not be initialized
        if not pygame.mixer.get_init():
            try:
                pygame.mixer.init(44100, -16, 2, 1024)
                print("Pygame mixer initialized")
            except Exception as e:
                print(f"Error initializing pygame mixer: {e}")
                self.is_enabled = False
        
        # the sfx folder is created if missing
        sfx_dir = resource_path("utils/sfx")
        if not os.path.exists(sfx_dir):
            print("Error: Sound effects directory does not exist.")
        
        try:
            self.sounds["menu_open"] = pygame.mixer.Sound(resource_path("utils/sfx/menu/menu_open.mp3"))
            self.sounds["menu_select"] = pygame.mixer.Sound(resource_path("utils/sfx/menu/menu_select.mp3"))
            self.sounds["menu_apply"] = pygame.mixer.Sound(resource_path("utils/sfx/menu/menu_close.mp3"))
            
            self.sounds["winning"] = pygame.mixer.Sound(resource_path("utils/sfx/results_screen/winningSFX.mp3"))
            
            self.sounds["fail"] = pygame.mixer.Sound(resource_path("utils/sfx/results_screen/failSFX.mp3"))
            
            self.sounds["hint"] = pygame.mixer.Sound(resource_path("utils/sfx/in-game/hint.mp3"))

            self.sounds["achievement"] = pygame.mixer.Sound(resource_path("utils/sfx/in-game/achievement.mp3"))

            cube_sfx_dir = resource_path("utils/sfx/cube_sfx")
            self.cube_sounds = []
            for name in sorted(os.listdir(cube_sfx_dir)):  # every cube_sfx_*.mp3 in the folder
                if name.endswith(".mp3"):
                    self.cube_sounds.append(pygame.mixer.Sound(os.path.join(cube_sfx_dir, name)))

            self._update_menu_volumes()
            self._update_cube_volumes()

        except Exception as e:
            print(f"Error loading sound effects: {e}")
            self.is_enabled = False
    
    def play(self, sound_name):
        """Play a sound effect by name if enabled and not played too recently"""
        if not self.is_enabled or sound_name not in self.sounds:
            return False
            
        # ignore requests that come too soon after the last play
        current_time = time.time()
        if sound_name in self.last_play_time:
            time_since_last = current_time - self.last_play_time[sound_name]
            if time_since_last < self.min_interval:
                return False
        
        try:
            self.sounds[sound_name].play()
            self.last_play_time[sound_name] = current_time
            return True
        except Exception as e:
            print(f"Error playing sound {sound_name}: {e}")
            return False
    
    def play_slider_sound(self, sound_name):
        """Play a sound effect for sliders with longer debounce (500ms)"""
        if not self.is_enabled or sound_name not in self.sounds:
            return False
            
        # sliders use a longer interval
        current_time = time.time()
        slider_interval = 0.5  # 500 ms for sliders
        if sound_name in self.last_play_time:
            time_since_last = current_time - self.last_play_time[sound_name]
            if time_since_last < slider_interval:
                return False
        
        try:
            self.sounds[sound_name].play()
            self.last_play_time[sound_name] = current_time
            return True
        except Exception as e:
            print(f"Error playing slider sound {sound_name}: {e}")
            return False
    
    def play_random_cube_sound(self):
        if not self.is_enabled or not hasattr(self, 'cube_sounds') or not self.cube_sounds:
            return False
            
        # cube sounds use a shorter interval
        current_time = time.time()
        cube_interval = 0.05  # 50 ms minimum interval between cube sounds
        if 'cube_sound' in self.last_play_time:
            time_since_last = current_time - self.last_play_time['cube_sound']
            if time_since_last < cube_interval:
                return False
        
        try:
            random_sound = random.choice(self.cube_sounds)
            random_sound.play()
            self.last_play_time['cube_sound'] = current_time
            return True
        except Exception as e:
            print(f"Error playing random cube sound: {e}")
            return False
    
    def set_volume(self, volume):
        """Sets volume for all sound effects (0.0 to 1.0), kept for backward compatibility."""
        self.set_master_volume(volume)
    
    def set_master_volume(self, volume):
        """Set master volume for all sounds (0.0 to 1.0)"""
        self.master_volume = max(0.0, min(1.0, volume))
        self._update_all_volumes()
    
    def set_music_volume(self, volume):
        """Set music volume (0.0 to 1.0)"""
        self.music_volume = max(0.0, min(1.0, volume))
        if pygame.mixer.get_init():
            pygame.mixer.music.set_volume(self.music_volume * self.master_volume)
    
    def set_effects_volume(self, volume):
        """Set effects volume (0.0 to 1.0)"""
        self.effects_volume = max(0.0, min(1.0, volume))
        self._update_cube_volumes()
    
    def set_menu_volume(self, volume):
        """Set menu volume (0.0 to 1.0)"""
        self.menu_volume = max(0.0, min(1.0, volume))
        self._update_menu_volumes()
    
    def _update_all_volumes(self):
        self._update_menu_volumes()
        self._update_cube_volumes()
        if pygame.mixer.get_init():
            pygame.mixer.music.set_volume(self.music_volume * self.master_volume)
    
    def _update_menu_volumes(self):
        if self.is_enabled and hasattr(self, 'sounds'):
            for sound_name, base_volume in MENU_GAINS.items():
                if sound_name in self.sounds:
                    self.sounds[sound_name].set_volume(base_volume * self.menu_volume * self.master_volume)
    
    def _update_cube_volumes(self):
        if self.is_enabled and hasattr(self, 'cube_sounds') and self.cube_sounds:
            for cube_sound in self.cube_sounds:
                cube_sound.set_volume(CUBE_GAIN * self.effects_volume * self.master_volume)

        # other in-game effects (win, fail, hint, achievement)
        if self.is_enabled and hasattr(self, 'sounds'):
            for sound_name, base_volume in EFFECT_GAINS.items():
                if sound_name in self.sounds:
                    self.sounds[sound_name].set_volume(base_volume * self.effects_volume * self.master_volume)
    
    def enable(self, enabled=True):
        self.is_enabled = enabled
    
    def load_volumes_from_settings(self, settings_manager):
        self.master_volume = settings_manager.get_master_volume() / 100.0
        self.music_volume = settings_manager.get_music_volume() / 100.0
        self.effects_volume = settings_manager.get_effects_volume() / 100.0
        self.menu_volume = settings_manager.get_menu_volume() / 100.0
        self._update_all_volumes()
    
    def duck_music(self):
        """Temporarily lowers the music volume while an important sound effect plays."""
        if pygame.mixer.get_init() and pygame.mixer.music.get_busy() and not self.is_music_ducked:
            self.original_music_volume = pygame.mixer.music.get_volume()
            target_volume = self.original_music_volume * self.duck_volume_ratio
            pygame.mixer.music.set_volume(target_volume)
            self.is_music_ducked = True
    
    def restore_music_volume(self):
        """Starts fading the music volume back to its original level after ducking."""
        if pygame.mixer.get_init() and self.is_music_ducked and self.original_music_volume is not None:
            # fade in instead of restoring instantly
            self.fade_target_volume = self.original_music_volume
            self.fade_start_time = time.time()
            self.is_fading_in = True
            # start at the ducked volume
            current_ducked_volume = self.original_music_volume * self.duck_volume_ratio
            pygame.mixer.music.set_volume(current_ducked_volume)
            
            # ducking ends but the fade keeps running
            self.is_music_ducked = False
    
    def update_music_fade(self):
        """Advances the music fade-in, run regularly from the game loop."""
        if not self.is_fading_in or self.fade_start_time is None:
            return
        
        current_time = time.time()
        elapsed_time = current_time - self.fade_start_time
        
        if elapsed_time >= self.fade_in_duration:
            # fade complete: set the final volume and clean up
            if pygame.mixer.get_init() and self.fade_target_volume is not None:
                pygame.mixer.music.set_volume(self.fade_target_volume)
            self._finish_fade_in()
        else:
            # smooth easing for the fade volume
            fade_progress = elapsed_time / self.fade_in_duration
            # ease-out curve
            eased_progress = 1 - (1 - fade_progress) ** 2
            
            if pygame.mixer.get_init() and self.fade_target_volume is not None:
                # volume between the ducked level and the target
                ducked_volume = self.fade_target_volume * self.duck_volume_ratio
                current_volume = ducked_volume + (self.fade_target_volume - ducked_volume) * eased_progress
                pygame.mixer.music.set_volume(current_volume)
    
    def _finish_fade_in(self):
        self.is_fading_in = False
        self.fade_start_time = None
        self.fade_target_volume = None
        self.original_music_volume = None
    
    def play_with_music_duck(self, sound_name, duck_duration=None):
        """Plays a sound effect with music ducking and an automatic restore."""
        if not self.is_enabled or sound_name not in self.sounds:
            return False
        
        # same too-soon check as above
        current_time = time.time()
        if sound_name in self.last_play_time:
            time_since_last = current_time - self.last_play_time[sound_name]
            if time_since_last < self.min_interval:
                return False
        
        try:
            self.duck_music()
            
            sound_channel = self.sounds[sound_name].play()
            self.last_play_time[sound_name] = current_time
            
            # restore time comes from the sound duration or the given duration
            if duck_duration is None and sound_channel:
                sound_length = self.sounds[sound_name].get_length()
                duck_duration = sound_length + 0.5  # plus a 500 ms buffer
            elif duck_duration is None:
                duck_duration = 3.0  # 3 seconds by default when the length is unknown
            
            # schedule the music volume restore with pygame's timer
            # USEREVENT + 10 matches MUSIC_RESTORE_EVENT in game.py
            pygame.time.set_timer(pygame.USEREVENT + 10, int(duck_duration * 1000))
            return True
            
        except Exception as e:
            print(f"Error playing sound with music duck {sound_name}: {e}")
            # restore the music even if the sound fails
            self.restore_music_volume()
            return False
        
    def test_sounds(self):
        print("Testing sound effects...")
        for sound_name in self.sounds:
            print(f"Playing {sound_name}...")
            self.play(sound_name)
            pygame.time.delay(500)  # half a second between sounds
