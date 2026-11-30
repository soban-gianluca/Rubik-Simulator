import hashlib
import json
import os
import socket
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime
from typing import Optional, Dict, List, Any

SUPABASE_URL = "https://veqhopyjcwayewxtigfc.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6InZlcWhvcHlqY3dheWV3eHRpZ2ZjIiwicm9sZSI6ImFub24iLCJpYXQiOjE3Njg0NDc1NzgsImV4cCI6MjA4NDAyMzU3OH0.xswKUcXLleLHiMXGfhEG8spstIp3Qw24jo-UXs2vmvo"


def generate_user_hash(user_id: str, created_at: str) -> str:
    """Stable per-user hash from user_id and created_at. It does not change when the username or region does."""
    unique_string = f"{user_id}:{created_at}"
    return hashlib.sha256(unique_string.encode()).hexdigest()[:32]


class SupabaseManager:
    
    def __init__(self):
        self.base_url = SUPABASE_URL
        self.api_key = SUPABASE_KEY
        self.headers = {
            "apikey": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Prefer": "return=representation"
        }
        self._user_hash = None
        self._user_id = None
        self._is_configured = self._check_configuration()
    
    def _check_configuration(self) -> bool:
        return (
            self.base_url != "https://your-project.supabase.co" and
            self.api_key != "your-anon-key" and
            "supabase.co" in self.base_url
        )
    
    def is_configured(self) -> bool:
        return self._is_configured
    
    def set_user_hash(self, user_id: str, created_at: str):
        self._user_hash = generate_user_hash(user_id, created_at)
        self._user_id = user_id
    
    def get_user_hash(self) -> Optional[str]:
        return self._user_hash

    @staticmethod
    def _failure_kind(error: Exception) -> str:
        """Tell a missing internet connection ("offline") apart from an unreachable or paused database ("server_down")."""
        if isinstance(error, urllib.error.HTTPError):
            return "server_down"
        try:
            socket.create_connection(("1.1.1.1", 443), timeout=3).close()
            return "server_down"
        except OSError:
            return "offline"
    
    def _make_request(self, method: str, endpoint: str, data: dict = None, params: dict = None) -> Optional[Any]:
        if not self._is_configured:
            return None
        
        url = f"{self.base_url}/rest/v1/{endpoint}"
        
        if params:
            query_string = urllib.parse.urlencode(params)
            url = f"{url}?{query_string}"
        
        try:
            if data:
                json_data = json.dumps(data).encode('utf-8')
            else:
                json_data = None
            
            request = urllib.request.Request(
                url,
                data=json_data,
                headers=self.headers,
                method=method
            )
            
            with urllib.request.urlopen(request, timeout=10) as response:
                response_data = response.read().decode('utf-8')
                if response_data:
                    return json.loads(response_data)
                return []
                
        except urllib.error.HTTPError as e:
            error_body = e.read().decode('utf-8') if e.fp else ""
            print(f"Supabase HTTP error {e.code}: {error_body}")
            return None
        except urllib.error.URLError as e:
            print(f"Supabase URL error: {e.reason}")
            return None
        except json.JSONDecodeError as e:
            print(f"Supabase JSON decode error: {e}")
            return None
        except Exception as e:
            print(f"Supabase request error: {e}")
            return None
    
    def submit_record(self, username: str, region: str, game_mode: str,
                      best_time: float = None, best_moves: int = None,
                      best_tps: float = None, total_solves: int = 0,
                      wins: int = 0, losses: int = 0) -> bool:
        """
        Submit or update a record to the global leaderboard.
        Writes go through the submit_record database function, which validates the
        values and only ever improves the stored bests (tables are read only for clients).
        """
        if not self._is_configured or not self._user_hash:
            return False

        data = {
            "p_user_hash": self._user_hash,
            "p_user_id": self._user_id,
            "p_username": username,
            "p_region": region,
            "p_game_mode": game_mode,
            "p_best_time": round(best_time, 3) if best_time is not None else None,
            "p_best_moves": best_moves,
            "p_best_tps": round(best_tps, 3) if best_tps is not None else None,
            "p_total_solves": total_solves or 0,
            "p_wins": wins or 0,
            "p_losses": losses or 0,
        }
        return self._make_request("POST", "rpc/submit_record", data) is not None

    def update_user_profile(self, new_username: str, new_region: str) -> bool:
        """Updates the username and region on all of the current user's records. Returns True on success."""
        if not self._is_configured or not self._user_hash:
            print("Cannot update profile: Supabase not configured or no user hash")
            return False

        data = {"p_user_hash": self._user_hash, "p_username": new_username, "p_region": new_region}
        return self._make_request("POST", "rpc/update_profile", data) is not None
    
    def get_leaderboard(self, game_mode: str = None, region: str = None, 
                        sort_by: str = "best_time", limit: int = 50,
                        ascending: bool = True) -> List[Dict]:
        """Fetches leaderboard entries, filtered by game_mode (easy, medium, hard, limited_time, limited_moves) and region, sorted by sort_by (best_time, best_moves, best_tps, total_solves). Returns a list of entries."""
        if not self._is_configured:
            return []
        
        params = {
            "select": "username,region,game_mode,best_time,best_moves,best_tps,total_solves,wins,losses,updated_at",
            "limit": str(limit)
        }
        
        filters = []
        if game_mode:
            filters.append(f"game_mode=eq.{game_mode}")
        if region and region != "All Regions":
            filters.append(f"region=eq.{region}")
        
        # Only include entries with the sorted field populated
        if sort_by == "best_time":
            filters.append("best_time=not.is.null")
        elif sort_by == "best_moves":
            filters.append("best_moves=not.is.null")
        elif sort_by == "best_tps":
            filters.append("best_tps=not.is.null")
        
        url = f"{self.base_url}/rest/v1/leaderboard"
        
        # Add filters as query params; an explicit select is required, the hidden user_hash column cannot be read
        query_parts = [f"select={params['select']}"]
        for f in filters:
            query_parts.append(f)
        
        order_direction = "asc" if ascending else "desc"
        # For best_time and best_moves, lower is better (ascending)
        # For best_tps and total_solves, higher is better (descending by default)
        if sort_by in ["best_tps", "total_solves"]:
            order_direction = "desc" if ascending else "asc"
        
        query_parts.append(f"order={sort_by}.{order_direction}.nullslast")
        query_parts.append(f"limit={limit}")
        
        if query_parts:
            url = f"{url}?{'&'.join(query_parts)}"
        
        try:
            request = urllib.request.Request(url, headers=self.headers, method="GET")
            
            with urllib.request.urlopen(request, timeout=10) as response:
                response_data = response.read().decode('utf-8')
                if response_data:
                    return (json.loads(response_data), None)  # (data, failure kind)
                return ([], None)

        except Exception as e:
            print(f"Error fetching leaderboard: {e}")
            return ([], self._failure_kind(e))
    
    def is_username_taken(self, username: str, exclude_user_hash: str = None) -> bool:
        """Whether a username is taken by another user (case-insensitive). exclude_user_hash skips the user's own entry."""
        if not self._is_configured:
            return False

        data = {"p_username": username, "p_user_hash": exclude_user_hash}
        return self._make_request("POST", "rpc/is_username_taken", data) is True  # on error, allow the operation
    
    def sync_all_records(self, username: str, region: str, records: dict) -> bool:
        """Syncs all local personal bests (as kept by PersonalBestManager) to the leaderboard. Returns True if every sync succeeded."""
        if not self._is_configured or not self._user_hash:
            return False
        
        success = True
        
        for game_mode, record in records.items():
            if game_mode == "freeplay":
                continue
            
            # submit only if there are records
            if record.get("total_solves", 0) > 0 or record.get("best_time") is not None:
                result = self.submit_record(
                    username=username,
                    region=region,
                    game_mode=game_mode,
                    best_time=record.get("best_time"),
                    best_moves=record.get("best_moves"),
                    best_tps=record.get("best_tps"),
                    total_solves=record.get("total_solves", 0),
                    wins=record.get("wins", 0),
                    losses=record.get("losses", 0)
                )
                if not result:
                    success = False
        
        return success
    
    def get_today_date_utc(self) -> str:
        from datetime import timezone
        utc_now = datetime.now(timezone.utc)
        return utc_now.strftime("%Y-%m-%d")
    
    def submit_daily_record(self, username: str, region: str, 
                           solve_time: float, moves: int, tps: float) -> bool:
        """
        Submit a daily cube record. Each user can only have one record per day.
        Uses the current UTC date to identify the daily challenge.
        """
        if not self._is_configured or not self._user_hash:
            return False
        
        # The database sets the (UTC) date itself and keeps the user's best solve of the day
        data = {
            "p_user_hash": self._user_hash,
            "p_user_id": self._user_id,
            "p_username": username,
            "p_region": region,
            "p_solve_time": round(solve_time, 3),
            "p_moves": moves,
            "p_tps": round(tps, 3),
        }
        return self._make_request("POST", "rpc/submit_daily_record", data) is not None
    
    def get_daily_leaderboard(self, region: str = None, limit: int = 50) -> List[Dict]:
        """Fetches today's daily leaderboard (UTC), fastest first, optionally filtered by region."""
        if not self._is_configured:
            return []
        
        daily_date = self.get_today_date_utc()
        
        filters = [f"daily_date=eq.{daily_date}", "solve_time=not.is.null"]
        
        if region and region != "All Regions":
            filters.append(f"region=eq.{region}")
        
        url = f"{self.base_url}/rest/v1/daily_leaderboard"
        query_parts = ["select=username,region,daily_date,solve_time,moves,tps,submitted_at"] + filters
        query_parts.append("order=solve_time.asc")
        query_parts.append(f"limit={limit}")
        
        url = f"{url}?{'&'.join(query_parts)}"
        
        try:
            request = urllib.request.Request(url, headers=self.headers, method="GET")
            
            with urllib.request.urlopen(request, timeout=10) as response:
                response_data = response.read().decode('utf-8')
                if response_data:
                    return (json.loads(response_data), None)  # (data, failure kind)
                return ([], None)

        except Exception as e:
            print(f"Error fetching daily leaderboard: {e}")
            return ([], self._failure_kind(e))


# global instance
_supabase_manager = None


def get_supabase_manager() -> SupabaseManager:
    global _supabase_manager
    if _supabase_manager is None:
        _supabase_manager = SupabaseManager()
    return _supabase_manager
