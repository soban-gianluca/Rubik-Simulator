import functools
import itertools

import numpy as np

# Sticker colors per color index (top, white, right, left, front, back faces of a solved cube).
# The colorblind schemes keep every pair of stickers clearly apart under that type of color blindness.
_RED_GREEN = {
    0: (1.0, 1.0, 0.0),     # Yellow
    1: (1.0, 1.0, 1.0),     # White
    2: (0.5, 0.22, 0.08),   # Dark red-brown
    3: (0.81, 0.67, 0.29),  # Light ochre
    4: (0.0, 0.25, 0.8),    # Deep blue
    5: (0.26, 0.68, 0.99),  # Sky blue
}
COLOR_SCHEMES = {
    "standard": {
        0: (1.0, 0.95, 0.0),   # Yellow
        1: (1.0, 1.0, 1.0),    # White
        2: (0.9, 0.1, 0.1),    # Red
        3: (1.0, 0.35, 0.0),   # Orange
        4: (0.0, 0.2, 0.9),    # Blue
        5: (0.0, 0.8, 0.2),    # Green
    },
    "protanopia": _RED_GREEN,
    "deuteranopia": _RED_GREEN,
    "tritanopia": {
        0: (0.98, 0.63, 0.78),  # Pink
        1: (1.0, 1.0, 1.0),     # White
        2: (0.85, 0.05, 0.1),   # Red
        3: (0.15, 0.56, 0.36),  # Green
        4: (0.33, 0.12, 0.84),  # Violet
        5: (0.56, 1.0, 0.88),   # Mint
    },
}
COLOR_SCHEME_ITEMS = [("Standard", "standard"), ("Protanopia (red weak)", "protanopia"),
                      ("Deuteranopia (green weak)", "deuteranopia"), ("Tritanopia (blue weak)", "tritanopia")]


def set_color_scheme(name):
    """Use a color scheme for every cube; the renderer must then call update_cube_colors()."""
    RubiksCube.color_map = COLOR_SCHEMES.get(name, COLOR_SCHEMES["standard"])


FACE_NAMES = ['top', 'bottom', 'right', 'left', 'front', 'back']
_SIDE_NORMALS = [(0, 1, 0), (0, -1, 0), (1, 0, 0), (-1, 0, 0), (0, 0, 1), (0, 0, -1)]

# Cube sizes the game offers (n x n x n) and the achievement that unlocks each (None: always)
CUBE_SIZES = {2: "first_solve", 3: None, 4: "first_medium", 5: "first_hard"}

# Every turn is a quarter turn of one layer: the axis it turns around (0 = x, 1 = y, 2 = z),
# which layer ("max" = the +axis side, "min" = the -axis side, "mid" = the middle slice) and
# the sign of its rotation around +axis when clockwise (as the renderer animates it).
# A digit prefix picks an inner layer counted from that face ("2R" is the layer behind R).
_TURNS = {'R': (0, 'max', -1), 'L': (0, 'min', 1), 'U': (1, 'max', -1), 'D': (1, 'min', 1),
          'F': (2, 'max', -1), 'B': (2, 'min', 1), 'M': (0, 'mid', -1), 'E': (1, 'mid', -1),
          'S': (2, 'mid', 1)}


def _cubie_of_slot(n, face_index, row, col):
    """Layer indices (0..n-1 along x, y, z) of the cubie carrying sticker (row, col) of a face.
    This mapping is critical - it determines how the logical cube maps to visual."""
    m = n - 1
    if face_index == 0:    # top
        return col, m, row
    if face_index == 1:    # bottom
        return col, 0, m - row
    if face_index == 2:    # right
        return m, m - row, m - col
    if face_index == 3:    # left
        return 0, m - row, col
    if face_index == 4:    # front
        return col, m - row, m
    return m - col, m - row, 0  # back


def _quarter_rotation(axis, sign):
    """Rotation matrix of sign * 90 degrees around +axis (right handed, like glRotatef)."""
    c, s = 0, sign
    if axis == 0:
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if axis == 1:
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


@functools.lru_cache(maxsize=None)
def _geometry(n):
    """Where every sticker slot of an n cube sits. Slot index = face index * n*n + row * n + col.
    Positions are doubled and centered (2 * layer - (n - 1)), so they are integers that a
    rotation around the cube's center maps onto each other."""
    count = 6 * n * n
    pos = np.zeros((count, 3), dtype=int)
    normal = np.zeros((count, 3), dtype=int)
    for f, row, col in itertools.product(range(6), range(n), range(n)):
        i = f * n * n + row * n + col
        pos[i] = [2 * c - (n - 1) for c in _cubie_of_slot(n, f, row, col)]
        normal[i] = _SIDE_NORMALS[f]
    slot_at = {(tuple(p), tuple(q)): i for i, (p, q) in enumerate(zip(pos, normal))}
    # Pattern "up" of each sticker on a solved cube: world up on the sides, towards the
    # back on top and towards the front underneath (upright when the cube is tipped forward)
    initial_up = np.array([(0, 0, -1) if q[1] > 0 else (0, 0, 1) if q[1] < 0 else (0, 1, 0)
                           for q in normal], dtype=int)
    return pos, normal, slot_at, initial_up


@functools.lru_cache(maxsize=None)
def _turn_table(n, axis, layer, sign):
    """Quarter turn of one layer: the slot every sticker lands in, which slots moved, and the
    rotation (for the stickers' pattern direction)."""
    pos, normal, slot_at, _ = _geometry(n)
    rot = _quarter_rotation(axis, sign)
    moved = pos[:, axis] == 2 * layer - (n - 1)
    dest = np.arange(len(pos))
    for i in np.nonzero(moved)[0]:
        dest[i] = slot_at[(tuple(rot @ pos[i]), tuple(rot @ normal[i]))]
    return dest, moved, rot


def parse_turn(notation, n):
    """(axis, layer index, clockwise sign) of a quarter turn such as "R", "3U'" or "M" on an
    n cube, or None if that turn does not exist there (a middle slice of an even cube)."""
    notation = notation.strip().upper().rstrip("'")
    depth = 1
    if len(notation) > 1 and notation[:-1].isdigit():
        depth, notation = int(notation[:-1]), notation[-1]
    if notation not in _TURNS:
        return None
    axis, side, sign = _TURNS[notation]
    if side == 'mid':
        if depth != 1 or n % 2 == 0:
            return None
        return axis, n // 2, sign
    if not 1 <= depth < n:
        return None
    return axis, (n - depth if side == 'max' else depth - 1), sign


def turn_names(n, face_turns_only=False):
    """Every quarter turn of an n cube, each layer once: the outer faces, the inner layers from
    the nearer face and, on odd cubes, the middle slices (for 3x3 this is the classic set)."""
    names = []
    for face in 'RLUDFB':
        for depth in range(1, 2 if face_turns_only else n // 2 + 1):
            name = face if depth == 1 else f"{depth}{face}"
            names += [name, name + "'"]
    if n % 2 and not face_turns_only and n > 1:
        for name in 'MES':
            names += [name, name + "'"]
    return names


class RubiksCube:
    color_map = COLOR_SCHEMES["standard"]

    def __init__(self, n=3):
        # Initialize a solved cube state
        # Each face is represented as an n x n array of colors
        # 0=white(top), 1=yellow(bottom), 2=red(right), 3=orange(left), 4=blue(front), 5=green(back)
        self.n = n
        self.faces = {name: np.full((n, n), i) for i, name in enumerate(FACE_NAMES)}
        # Move history for undo functionality
        self.move_history = []
        self.reset_sticker_tracking()

    # ------------------------------------------------------------ physical stickers
    # Colors alone do not say which physical sticker is where, nor how it is turned. Skins
    # with patterns need both, so every sticker carries an id (permuted exactly like the
    # colors) and the direction its pattern points ("up"), rotated with each layer turn.
    def reset_sticker_tracking(self):
        n2 = self.n * self.n
        self.tags = {name: np.arange(i * n2, (i + 1) * n2).reshape(self.n, self.n)
                     for i, name in enumerate(FACE_NAMES)}
        self.sticker_up = _geometry(self.n)[3].copy()

    def _slot(self, x, y, z, face_index):
        """(face name, row, col) of the sticker on side ``face_index`` of the cubie at doubled
        centered position (x, y, z), or None if that side is inside the cube."""
        i = _geometry(self.n)[2].get(((x, y, z), _SIDE_NORMALS[face_index]))
        if i is None:
            return None
        n2 = self.n * self.n
        return FACE_NAMES[i // n2], (i % n2) // self.n, i % self.n

    def get_sticker(self, x, y, z, face_index):
        """(sticker id, pattern up vector) of the sticker on side ``face_index`` of the cubie
        at (x, y, z), or (-1, None) if that side is inside the cube."""
        slot = self._slot(x, y, z, face_index)
        if slot is None:
            return -1, None
        tag = int(self.tags[slot[0]][slot[1], slot[2]])
        return tag, self.sticker_up[tag]

    def get_color_index(self, x, y, z, face_index):
        """Color index (0-5) of the sticker on side ``face_index`` of the cubie at (x, y, z),
        or -1 if that side is inside the cube."""
        slot = self._slot(x, y, z, face_index)
        if slot is None:
            return -1
        return int(self.faces[slot[0]][slot[1], slot[2]])

    def get_cube_color(self, x, y, z, face_index):
        """Get the color for a specific cube face at position (x,y,z)"""
        index = self.get_color_index(x, y, z, face_index)
        return self.color_map[index] if index >= 0 else (0.1, 0.1, 0.1)

    # ------------------------------------------------------------ turns
    def is_valid_move(self, move_notation):
        """Whether a turn such as "R", "2U'" or "M" exists on this cube."""
        return parse_turn(move_notation.rstrip('2') if len(move_notation) > 1 else move_notation,
                          self.n) is not None

    def turn(self, name, clockwise=True):
        """Quarter turn of one layer ("R", "3F", "M", ...): colors, sticker ids and pattern
        directions all move with it."""
        spec = parse_turn(name, self.n)
        if spec is None:
            print(f"Unknown move: {name}")
            return
        self.move_history.append((name, clockwise))
        axis, layer, sign = spec
        dest, moved, rot = _turn_table(self.n, axis, layer, sign if clockwise else -sign)
        shape = (self.n, self.n)
        colors = np.concatenate([self.faces[f].ravel() for f in FACE_NAMES])
        tags = np.concatenate([self.tags[f].ravel() for f in FACE_NAMES])
        new_colors, new_tags = np.empty_like(colors), np.empty_like(tags)
        new_colors[dest], new_tags[dest] = colors, tags
        moved_tags = tags[moved]
        self.sticker_up[moved_tags] = self.sticker_up[moved_tags] @ rot.T
        size = self.n * self.n
        for i, f in enumerate(FACE_NAMES):
            self.faces[f] = new_colors[i * size:(i + 1) * size].reshape(shape)
            self.tags[f] = new_tags[i * size:(i + 1) * size].reshape(shape)

    def move_R(self, clockwise=True):
        self.turn('R', clockwise)

    def move_L(self, clockwise=True):
        self.turn('L', clockwise)

    def move_U(self, clockwise=True):
        self.turn('U', clockwise)

    def move_D(self, clockwise=True):
        self.turn('D', clockwise)

    def move_F(self, clockwise=True):
        self.turn('F', clockwise)

    def move_B(self, clockwise=True):
        self.turn('B', clockwise)

    def move_M(self, clockwise=True):
        """Middle slice between L and R (turns the way R does)"""
        self.turn('M', clockwise)

    def move_E(self, clockwise=True):
        """Equatorial slice between U and D (turns the way U does)"""
        self.turn('E', clockwise)

    def move_S(self, clockwise=True):
        """Standing slice between F and B (turns the way B does)"""
        self.turn('S', clockwise)

    # Revolutionary movement system - Enhanced slice moves for 6-movement face system
    def move_row(self, face_name, row_index, direction='right'):
        """Move a specific row of a face (0=top, 1=middle, 2=bottom)"""
        self.move_history.append(('row', face_name, row_index, direction))
        
        clockwise = (direction == 'right')
        
        if row_index == 0:  # Top row
            self.move_U(clockwise)
        elif row_index == 2:  # Bottom row
            self.move_D(not clockwise)  # D moves opposite to visual direction
        else:  # Middle row (row_index == 1)
            self.move_E(not clockwise)  # E moves opposite to U
    
    def move_column(self, face_name, col_index, direction='up'):
        """Move a specific column of a face (0=left, 1=middle, 2=right)"""
        self.move_history.append(('col', face_name, col_index, direction))
        
        clockwise = (direction == 'up')
        
        if col_index == 0:  # Left column
            if face_name in ['front', 'back']:
                self.move_L(clockwise)
            else:
                self.move_L(clockwise)
        elif col_index == 2:  # Right column
            if face_name in ['front', 'back']:
                self.move_R(not clockwise)  # R moves opposite to visual direction
            else:
                self.move_R(not clockwise)
        else:  # Middle column (col_index == 1)
            self.move_M(clockwise)

    def move_face_row(self, face_name, row_index, clockwise=True):
        """Move a specific row relative to a face"""
        self.move_history.append(('face_row', face_name, row_index, clockwise))
        
        if face_name == 'front':
            if row_index == 0:  # Top row of front face
                self.move_U(clockwise)
            elif row_index == 1:  # Middle row of front face
                self.move_E(not clockwise)
            else:  # Bottom row of front face
                self.move_D(not clockwise)
                
        elif face_name == 'back':
            if row_index == 0:  # Top row of back face
                self.move_U(not clockwise)  # Reversed for back view
            elif row_index == 1:  # Middle row of back face
                self.move_E(clockwise)
            else:  # Bottom row of back face
                self.move_D(clockwise)
                
        elif face_name == 'right':
            if row_index == 0:  # Top row of right face
                self.move_U(clockwise)
            elif row_index == 1:  # Middle row of right face
                self.move_E(not clockwise)
            else:  # Bottom row of right face
                self.move_D(not clockwise)
                
        elif face_name == 'left':
            if row_index == 0:  # Top row of left face
                self.move_U(not clockwise)
            elif row_index == 1:  # Middle row of left face
                self.move_E(clockwise)
            else:  # Bottom row of left face
                self.move_D(clockwise)
                
        elif face_name == 'top':
            if row_index == 0:  # Front edge of top face
                self.move_F(clockwise)
            elif row_index == 1:  # Middle slice of top face
                self.move_S(clockwise)
            else:  # Back edge of top face
                self.move_B(not clockwise)
                
        elif face_name == 'bottom':
            if row_index == 0:  # Front edge of bottom face
                self.move_F(not clockwise)
            elif row_index == 1:  # Middle slice of bottom face
                self.move_S(not clockwise)
            else:  # Back edge of bottom face
                self.move_B(clockwise)

    def move_face_column(self, face_name, col_index, clockwise=True):
        """Move a specific column relative to a face"""
        self.move_history.append(('face_col', face_name, col_index, clockwise))
        
        if face_name == 'front':
            if col_index == 0:  # Left column of front face
                self.move_L(clockwise)
            elif col_index == 1:  # Middle column of front face
                self.move_M(clockwise)
            else:  # Right column of front face
                self.move_R(not clockwise)
                
        elif face_name == 'back':
            if col_index == 0:  # Left column of back face (right from back view)
                self.move_R(clockwise)
            elif col_index == 1:  # Middle column of back face
                self.move_M(not clockwise)
            else:  # Right column of back face (left from back view)
                self.move_L(not clockwise)
                
        elif face_name == 'right':
            if col_index == 0:  # Front column of right face
                self.move_F(clockwise)
            elif col_index == 1:  # Middle column of right face
                self.move_S(clockwise)
            else:  # Back column of right face
                self.move_B(not clockwise)
                
        elif face_name == 'left':
            if col_index == 0:  # Back column of left face
                self.move_B(clockwise)
            elif col_index == 1:  # Middle column of left face
                self.move_S(not clockwise)
            else:  # Front column of left face
                self.move_F(not clockwise)
                
        elif face_name == 'top':
            if col_index == 0:  # Left edge of top face
                self.move_L(clockwise)
            elif col_index == 1:  # Middle slice of top face
                self.move_M(clockwise)
            else:  # Right edge of top face
                self.move_R(not clockwise)
                
        elif face_name == 'bottom':
            if col_index == 0:  # Left edge of bottom face
                self.move_L(not clockwise)
            elif col_index == 1:  # Middle slice of bottom face
                self.move_M(not clockwise)
            else:  # Right edge of bottom face
                self.move_R(clockwise)
    
    def execute_move(self, move_notation):
        """Execute a move using standard Rubik's cube notation or revolutionary notation"""
        move_notation = move_notation.strip().upper()
        
        # Handle revolutionary face-relative moves
        if move_notation.startswith('REV_'):
            parts = move_notation.split('_')
            if len(parts) >= 4:
                # Format: REV_FACE_TYPE_INDEX_DIRECTION
                # Example: REV_FRONT_ROW_1_RIGHT or REV_TOP_COL_2_UP
                face = parts[1].lower()
                move_type = parts[2].lower()
                index = int(parts[3])
                direction = parts[4].lower() if len(parts) > 4 else 'right'
                
                if move_type == 'row':
                    clockwise = (direction == 'right')
                    self.move_face_row(face, index, clockwise)
                elif move_type == 'col':
                    clockwise = (direction == 'up')
                    self.move_face_column(face, index, clockwise)
                return
        
        # Handle double moves (2)
        if move_notation.endswith('2'):
            base_move = move_notation[:-1]
            self.execute_move(base_move)
            self.execute_move(base_move)
            return
            
        # Handle wide moves (w)
        if move_notation.endswith('W') or move_notation.endswith("W'"):
            if move_notation.endswith("W'"):
                base_face = move_notation[:-2]
                clockwise = False
            else:
                base_face = move_notation[:-1]
                clockwise = True
            self._execute_wide_move(base_face, clockwise)
            return
        
        # Single layer turns: R, R', 2R, M, ...
        self.turn(move_notation.rstrip("'"), not move_notation.endswith("'"))
    
    def _execute_wide_move(self, face, clockwise=True):
        """Execute a wide move (face + middle slice)"""
        if face == 'R':
            self.move_R(clockwise)
            self.move_M(not clockwise)  # M moves opposite to R
        elif face == 'L':
            self.move_L(clockwise)
            self.move_M(clockwise)  # M moves same as L
        elif face == 'U':
            self.move_U(clockwise)
            self.move_E(not clockwise)  # E moves opposite to U
        elif face == 'D':
            self.move_D(clockwise)
            self.move_E(clockwise)  # E moves same as D
        elif face == 'F':
            self.move_F(clockwise)
            self.move_S(clockwise)  # S moves same as F
        elif face == 'B':
            self.move_B(clockwise)
            self.move_S(not clockwise)  # S moves opposite to B
    
    def undo_last_move(self):
        """Undo the last move"""
        if not self.move_history:
            return False
        
        last_move, was_clockwise = self.move_history.pop()
        
        # Execute the opposite move
        self.turn(last_move, not was_clockwise)
        
        # Remove the undo move from history
        self.move_history.pop()
        return True
    
    def scramble(self, num_moves=20):
        """Scramble the cube with random moves"""
        import random
        moves = turn_names(self.n)
        
        # Clear history before scrambling
        self.move_history.clear()
        
        for _ in range(num_moves):
            move = random.choice(moves)
            self.execute_move(move)
        
        # Clear history after scrambling so undo doesn't undo scramble
        self.move_history.clear()
    
    def get_daily_scramble_sequence(self, num_moves=20):
        """Generate a deterministic scramble sequence based on UTC date.
        The same sequence will be generated for all players on the same day."""
        import random
        from datetime import datetime, timezone
        
        # Get current UTC date as seed
        utc_now = datetime.now(timezone.utc)
        date_seed = int(utc_now.strftime("%Y%m%d"))  # e.g., 20260119
        
        # Create a random generator with the date as seed
        daily_random = random.Random(date_seed)
        
        moves = turn_names(self.n)
        
        # Generate the scramble sequence
        scramble_sequence = []
        for _ in range(num_moves):
            move = daily_random.choice(moves)
            scramble_sequence.append(move)
        
        return scramble_sequence
    
    def scramble_daily(self, num_moves=20):
        """Scramble the cube using the daily deterministic scramble.
        All players get the same scramble for the current UTC date."""
        # Clear history before scrambling
        self.move_history.clear()
        
        # Get the daily scramble sequence
        scramble_sequence = self.get_daily_scramble_sequence(num_moves)
        
        # Execute each move
        for move in scramble_sequence:
            self.execute_move(move)
        
        # Clear history after scrambling so undo doesn't undo scramble
        self.move_history.clear()
        
        return scramble_sequence
    
    def is_solved(self):
        """Check if the cube is in solved state"""
        for face_name, face_array in self.faces.items():
            if not np.all(face_array == face_array[0, 0]):
                return False
        return True
    
    def get_state(self):
        """Get the current cube state for saving"""
        return {
            'faces': {face_name: face_array.copy() for face_name, face_array in self.faces.items()},
            'move_history': self.move_history.copy(),
            'tags': {face_name: tag_array.copy() for face_name, tag_array in self.tags.items()},
            'sticker_up': self.sticker_up.copy(),
        }
    
    def set_state(self, state):
        """Restore the cube state from a saved state"""
        if 'faces' in state:
            self.n = len(state['faces']['top'])
            self.faces = {face_name: face_array.copy() for face_name, face_array in state['faces'].items()}
        if 'move_history' in state:
            self.move_history = state['move_history'].copy()
        if 'tags' in state and 'sticker_up' in state:
            self.tags = {face_name: tag_array.copy() for face_name, tag_array in state['tags'].items()}
            self.sticker_up = state['sticker_up'].copy()
        else:
            self.reset_sticker_tracking()