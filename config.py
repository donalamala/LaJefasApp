import os
import json
from typing import Optional, Dict, Any
import streamlit as st

class ConfigManager:
    def __init__(self):
        self.config_file = "app_config.json"
        self.load_config()
    
    def load_config(self) -> Dict[str, Any]:
        """Load configuration from file or create default"""
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, 'r') as f:
                    return json.load(f)
            except (json.JSONDecodeError, FileNotFoundError):
                pass
        
        return {
            "agentops_api_key": "",
            "youtube_credentials_path": "",
            "default_privacy": "private",
            "default_category": "People & Blogs",
            "auto_cleanup_temp_files": True,
            "max_file_size_mb": 128,
            "supported_video_formats": ["mp4", "avi", "mov", "mkv", "webm"],
            "supported_thumbnail_formats": ["png", "jpg", "jpeg", "gif"]
        }
    
    def save_config(self, config: Dict[str, Any]):
        """Save configuration to file"""
        try:
            with open(self.config_file, 'w') as f:
                json.dump(config, f, indent=2)
        except Exception as e:
            st.error(f"Failed to save configuration: {str(e)}")
    
    def get_env_vars(self) -> Dict[str, Optional[str]]:
        """Get configuration from environment variables"""
        return {
            "AGENTOPS_API_KEY": os.getenv("AGENTOPS_API_KEY"),
            "YOUTUBE_CREDENTIALS_PATH": os.getenv("YOUTUBE_CREDENTIALS_PATH"),
            "YOUTUBE_TOKEN_PATH": os.getenv("YOUTUBE_TOKEN_PATH", "token.json"),
        }
    
    def validate_api_key(self, api_key: str) -> bool:
        """Basic validation for AgentOps API key format"""
        return len(api_key) > 10 and api_key.replace('-', '').replace('_', '').isalnum()
    
    def validate_credentials_file(self, file_content: bytes) -> bool:
        """Validate YouTube API credentials file"""
        try:
            credentials = json.loads(file_content)
            required_fields = ["client_id", "client_secret", "auth_uri", "token_uri"]
            
            if "installed" in credentials:
                client_info = credentials["installed"]
            elif "web" in credentials:
                client_info = credentials["web"]
            else:
                return False
            
            return all(field in client_info for field in required_fields)
        except (json.JSONDecodeError, KeyError):
            return False
    
    def get_secure_api_key(self) -> Optional[str]:
        """Get API key from session state or environment"""
        if 'agentops_api_key' in st.session_state:
            return st.session_state.agentops_api_key
        return os.getenv("AGENTOPS_API_KEY")
    
    def cleanup_temp_files(self):
        """Clean up temporary files"""
        temp_patterns = ["temp_video_", "temp_thumbnail_", "scheduled_video_", "scheduled_thumbnail_"]
        
        for filename in os.listdir("."):
            if any(filename.startswith(pattern) for pattern in temp_patterns):
                try:
                    os.remove(filename)
                except OSError:
                    pass  # File might be in use
    
    def get_file_size_mb(self, file_obj) -> float:
        """Get file size in MB"""
        file_obj.seek(0, 2)  # Seek to end
        size = file_obj.tell()
        file_obj.seek(0)  # Reset to beginning
        return size / (1024 * 1024)  # Convert to MB