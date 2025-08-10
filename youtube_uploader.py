import os
import json
import datetime
from typing import Optional, Dict, Any
import agentops
from agentops.sdk.decorators import agent, operation, tool, trace
import google.auth
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
import schedule
import time
import threading
from dataclasses import dataclass

SCOPES = ['https://www.googleapis.com/auth/youtube.upload']
API_SERVICE_NAME = 'youtube'
API_VERSION = 'v3'

@dataclass
class VideoSchedule:
    title: str
    description: str
    tags: list
    category_id: str
    privacy_status: str
    video_file_path: str
    thumbnail_path: Optional[str]
    scheduled_time: datetime.datetime

@agent(name="YouTubeUploaderAgent")
class YouTubeUploader:
    def __init__(self, credentials_path: str, token_path: str = "token.json"):
        self.credentials_path = credentials_path
        self.token_path = token_path
        self.service = None
        self.scheduled_uploads = []
        self.scheduler_thread = None
        self.running = False
        
    @operation
    def authenticate(self) -> bool:
        """Authenticate with YouTube API using OAuth2"""
        creds = None
        
        if os.path.exists(self.token_path):
            creds = Credentials.from_authorized_user_file(self.token_path, SCOPES)
        
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not os.path.exists(self.credentials_path):
                    raise FileNotFoundError(f"Credentials file not found: {self.credentials_path}")
                
                flow = InstalledAppFlow.from_client_secrets_file(
                    self.credentials_path, SCOPES)
                creds = flow.run_local_server(port=0)
            
            with open(self.token_path, 'w') as token:
                token.write(creds.to_json())
        
        self.service = build(API_SERVICE_NAME, API_VERSION, credentials=creds)
        return True
    
    @tool(name="VideoUploadTool", cost=0.10)
    def upload_video(
        self,
        video_file_path: str,
        title: str,
        description: str,
        tags: list = None,
        category_id: str = "22",  # Default to People & Blogs
        privacy_status: str = "private",
        thumbnail_path: str = None
    ) -> Dict[str, Any]:
        """Upload a video to YouTube"""
        if not self.service:
            raise Exception("Not authenticated. Call authenticate() first.")
        
        if not os.path.exists(video_file_path):
            raise FileNotFoundError(f"Video file not found: {video_file_path}")
        
        tags = tags or []
        
        body = {
            'snippet': {
                'title': title,
                'description': description,
                'tags': tags,
                'categoryId': category_id
            },
            'status': {
                'privacyStatus': privacy_status,
                'selfDeclaredMadeForKids': False
            }
        }
        
        media = MediaFileUpload(video_file_path, chunksize=-1, resumable=True)
        
        try:
            insert_request = self.service.videos().insert(
                part=",".join(body.keys()),
                body=body,
                media_body=media
            )
            
            response = self._resumable_upload(insert_request)
            
            if thumbnail_path and os.path.exists(thumbnail_path):
                self._upload_thumbnail(response['id'], thumbnail_path)
            
            return {
                'success': True,
                'video_id': response['id'],
                'video_url': f"https://www.youtube.com/watch?v={response['id']}",
                'title': title,
                'upload_time': datetime.datetime.now().isoformat()
            }
            
        except HttpError as e:
            return {
                'success': False,
                'error': f"HTTP error occurred: {e}",
                'details': e.content.decode() if e.content else None
            }
        except Exception as e:
            return {
                'success': False,
                'error': f"An error occurred: {str(e)}"
            }
    
    @operation
    def _resumable_upload(self, insert_request):
        """Execute the upload with resumable upload support"""
        response = None
        error = None
        retry = 0
        
        while response is None:
            try:
                status, response = insert_request.next_chunk()
                if response is not None:
                    if 'id' in response:
                        return response
                    else:
                        raise Exception(f"Upload failed with unexpected response: {response}")
            except HttpError as e:
                if e.resp.status in [500, 502, 503, 504]:
                    error = f"Retriable HTTP error {e.resp.status}: {e.content}"
                    retry += 1
                    if retry > 5:
                        raise Exception(f"Maximum retries exceeded: {error}")
                    time.sleep(2 ** retry)
                else:
                    raise
        
        return response
    
    @tool(name="ThumbnailUploadTool", cost=0.02)
    def _upload_thumbnail(self, video_id: str, thumbnail_path: str):
        """Upload a custom thumbnail for the video"""
        try:
            self.service.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(thumbnail_path)
            ).execute()
        except HttpError as e:
            print(f"Thumbnail upload failed: {e}")
    
    @operation
    def schedule_upload(self, video_schedule: VideoSchedule):
        """Schedule a video upload for a specific time"""
        self.scheduled_uploads.append(video_schedule)
        
        def upload_job():
            result = self.upload_video(
                video_file_path=video_schedule.video_file_path,
                title=video_schedule.title,
                description=video_schedule.description,
                tags=video_schedule.tags,
                category_id=video_schedule.category_id,
                privacy_status=video_schedule.privacy_status,
                thumbnail_path=video_schedule.thumbnail_path
            )
            
            if result['success']:
                print(f"Scheduled upload completed: {result['video_url']}")
            else:
                print(f"Scheduled upload failed: {result['error']}")
            
            self.scheduled_uploads = [s for s in self.scheduled_uploads if s != video_schedule]
        
        schedule.every().day.at(video_schedule.scheduled_time.strftime("%H:%M")).do(upload_job)
        
        if not self.running:
            self.start_scheduler()
    
    @operation
    def start_scheduler(self):
        """Start the background scheduler thread"""
        if self.running:
            return
        
        self.running = True
        
        def run_scheduler():
            while self.running:
                schedule.run_pending()
                time.sleep(60)  # Check every minute
        
        self.scheduler_thread = threading.Thread(target=run_scheduler, daemon=True)
        self.scheduler_thread.start()
    
    @operation
    def stop_scheduler(self):
        """Stop the background scheduler"""
        self.running = False
        if self.scheduler_thread:
            self.scheduler_thread.join(timeout=5)
    
    @operation
    def get_scheduled_uploads(self) -> list:
        """Get list of scheduled uploads"""
        return [
            {
                'title': s.title,
                'scheduled_time': s.scheduled_time.isoformat(),
                'video_file': s.video_file_path
            }
            for s in self.scheduled_uploads
        ]
    
    @operation
    def cancel_scheduled_upload(self, title: str) -> bool:
        """Cancel a scheduled upload by title"""
        original_count = len(self.scheduled_uploads)
        self.scheduled_uploads = [s for s in self.scheduled_uploads if s.title != title]
        schedule.clear(title)
        return len(self.scheduled_uploads) < original_count

@trace(name="YouTubeUploaderWorkflow", tags=["youtube", "upload", "scheduler"])
class YouTubeUploaderService:
    def __init__(self, agentops_api_key: str, credentials_path: str):
        agentops.init(agentops_api_key, tags=["youtube", "uploader", "scheduler"])
        self.uploader = YouTubeUploader(credentials_path)
    
    @operation
    def initialize(self) -> bool:
        """Initialize the YouTube uploader service"""
        try:
            return self.uploader.authenticate()
        except Exception as e:
            agentops.record({
                'event_type': 'error',
                'message': f"Failed to initialize YouTube uploader: {str(e)}"
            })
            return False
    
    @operation
    def upload_video_now(self, **kwargs) -> Dict[str, Any]:
        """Upload a video immediately"""
        return self.uploader.upload_video(**kwargs)
    
    @operation
    def schedule_video_upload(self, scheduled_time: str, **kwargs) -> bool:
        """Schedule a video upload for later"""
        try:
            schedule_dt = datetime.datetime.fromisoformat(scheduled_time)
            video_schedule = VideoSchedule(
                scheduled_time=schedule_dt,
                **kwargs
            )
            self.uploader.schedule_upload(video_schedule)
            return True
        except Exception as e:
            agentops.record({
                'event_type': 'error',
                'message': f"Failed to schedule upload: {str(e)}"
            })
            return False
    
    @operation
    def get_upload_status(self) -> Dict[str, Any]:
        """Get the current status of uploads"""
        return {
            'scheduled_uploads': self.uploader.get_scheduled_uploads(),
            'scheduler_running': self.uploader.running
        }
    
    def shutdown(self):
        """Shutdown the service"""
        self.uploader.stop_scheduler()
        agentops.end_trace(end_state="Success")