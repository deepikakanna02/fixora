import os
import logging
import httpx
from slack_sdk.web.async_client import AsyncWebClient
from app.models import FailureRecord, FailureAnalysis

logger = logging.getLogger(__name__)


def jenkins_job_path(job_name: str) -> str:
    """'team/api/main' -> 'team/job/api/job/main' (Jenkins folder URLs)."""
    return "/job/".join(part for part in job_name.split("/") if part)


def _category_text(category) -> str:
    # f"{enum}" on a (str, Enum) prints "FailureCategory.BUILD_ERROR" on
    # Python 3.12+, so use the value explicitly.
    return getattr(category, "value", category) or "UNKNOWN"

class JenkinsAutoRetry:
    """
    Automatically triggers a Jenkins rebuild for safe-to-retry failure categories
    (e.g., NETWORK_TIMEOUT, CONFIG_ERROR) when confidence is high.
    
    Controlled by env vars:
    - AUTO_RETRY_ENABLED: true/false (default: false for safety)
    - AUTO_RETRY_CATEGORIES: comma-separated list (default: NETWORK_TIMEOUT)
    - AUTO_RETRY_MIN_CONFIDENCE: minimum confidence to trigger (default: 0.85)
    """
    
    def __init__(self):
        self.enabled = os.getenv("AUTO_RETRY_ENABLED", "false").lower() == "true"
        self.jenkins_url = os.getenv("JENKINS_URL", "")
        self.jenkins_user = os.getenv("JENKINS_USER", "")
        self.jenkins_token = os.getenv("JENKINS_API_TOKEN", "")
        self.retry_categories = set(
            os.getenv("AUTO_RETRY_CATEGORIES", "NETWORK_TIMEOUT").upper().split(",")
        )
        self.min_confidence = float(os.getenv("AUTO_RETRY_MIN_CONFIDENCE", "0.85"))
    
    async def maybe_retry(
        self, 
        job_name: str, 
        build_number: int, 
        category: str, 
        confidence: float
    ) -> dict:
        """
        Returns {"retried": True/False, "reason": str}
        """
        if not self.enabled:
            return {"retried": False, "reason": "auto-retry disabled"}
        
        if not self.jenkins_url:
            return {"retried": False, "reason": "Jenkins not configured"}
        
        if category.upper() not in self.retry_categories:
            return {"retried": False, "reason": f"{category} not in retry categories"}
        
        if confidence < self.min_confidence:
            return {"retried": False, "reason": f"confidence {confidence:.2f} below threshold {self.min_confidence}"}
        
        # Trigger rebuild: POST to Jenkins build endpoint
        # URL format: /job/{job_name}/build  (handles / in job names as /job/ separators)
        url = f"{self.jenkins_url}/job/{jenkins_job_path(job_name)}/build"
        
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.post(
                    url,
                    auth=(self.jenkins_user, self.jenkins_token),
                    data={"json": '{"parameter": [{"name": "AUTO_RETRY", "value": "true"}]}'}
                )
                if resp.status_code in (200, 201):
                    logger.info(
                        "Auto-retry triggered for %s #%d (category=%s, confidence=%.2f)",
                        job_name, build_number, category, confidence
                    )
                    return {"retried": True, "reason": f"Triggered rebuild for {category} (confidence={confidence:.2f})"}
                else:
                    return {"retried": False, "reason": f"Jenkins returned {resp.status_code}"}
        except Exception as e:
            logger.warning("Auto-retry failed: %s", e)
            return {"retried": False, "reason": str(e)}

class SlackNotifier:
    def __init__(self):
        token = os.getenv("SLACK_BOT_TOKEN")
        self.client = AsyncWebClient(token=token) if token else None
        self.channel = os.getenv("SLACK_CHANNEL", "#ci-alerts")
        self.enabled = bool(token)
    
    async def post_failure_analysis(self, record: FailureRecord) -> bool:
        if not self.enabled or not self.client:
            return False
            
        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "🚨 CI/CD Failure Analysis",
                    "emoji": True
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Job:* {record.job_name} | *Build:* #{record.build_number}"
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Category:* {record.category}"
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Root Cause:*\n>{record.root_cause}"
                }
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Suggested Fix:*\n{record.suggested_fix}"
                }
            }
        ]
        
        try:
            await self.client.chat_postMessage(
                channel=self.channel,
                blocks=blocks,
                text="CI/CD Failure Analysis Alert"
            )
            return True
        except Exception as e:
            logger.error(f"Error posting to Slack: {e}")
            return False

class JenkinsNotifier:
    def __init__(self):
        self.base_url = os.getenv("JENKINS_URL", "")
        self.user = os.getenv("JENKINS_USER", "")
        self.token = os.getenv("JENKINS_API_TOKEN", "")
        self.enabled = bool(self.base_url and self.user and self.token)
    
    async def post_build_comment(self, job_name: str, build_number: int, 
                                  analysis: FailureAnalysis) -> bool:
        if not self.enabled:
            return False
            
        url = f"{self.base_url}/job/{jenkins_job_path(job_name)}/{build_number}/submitDescription"
        description = (f"Category: {_category_text(analysis.category)}\n"
                       f"Root Cause: {analysis.root_cause}\n"
                       f"Suggested Fix: {analysis.suggested_fix}")
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    url,
                    auth=(self.user, self.token),
                    data={"description": description}
                )
                response.raise_for_status()
                return True
        except Exception as e:
            logger.error(f"Error posting to Jenkins: {e}")
            return False

class Notifier:
    def __init__(self):
        self.slack = SlackNotifier()
        self.jenkins = JenkinsNotifier()
        self.auto_retry = JenkinsAutoRetry()
    
    async def notify(self, record: FailureRecord, analysis: FailureAnalysis) -> dict:
        results = {}
        if self.slack.enabled:
            results['slack'] = await self.slack.post_failure_analysis(record)
        if self.jenkins.enabled:
            results['jenkins'] = await self.jenkins.post_build_comment(
                record.job_name, record.build_number, analysis
            )
        
        results['auto_retry'] = await self.auto_retry.maybe_retry(
            record.job_name, record.build_number, record.category or "UNKNOWN", analysis.confidence
        )
        return results
