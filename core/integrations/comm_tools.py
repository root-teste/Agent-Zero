"""Communication tools - notifications, messages, and WhatsApp integration."""
import requests
from ..guard.integration_secrets import secret_value
import json
from datetime import datetime, timezone

from ..config import settings


class CommUnavailable(Exception):
    pass


def comm_notifications(channel: str = "telegram", message: str = "", level: str = "info"):
    """Send notifications to external channels.
    
    Args:
        channel: Notification channel (telegram, discord, email)
        message: Message to send
        level: Severity level (info, warning, critical)
    
    Returns:
        Status of notification delivery
    """
    # For now, return placeholder - in production, integrate with actual services
    return {
        "available": False,
        "error": "Notification sending not yet implemented",
        "channel": channel,
        "message_length": len(message),
        "level": level,
        "recommendation": "Configure Telegram/Discord webhooks in .env"
    }


def comm_messages():
    """Get recent messages from communication platforms.
    
    Checks:
    - Chatwoot (customer support)
    - Evolution API (WhatsApp)
    
    Returns:
        Recent messages and conversations
    """
    messages = []
    
    # 1. Check Chatwoot
    try:
        response = requests.get(
            f"http://{settings.LAB_HOST_SERVER2}:3001/api/v1/accounts/1/conversations",
            headers={"api_access_token": secret_value('integration_1')},
            timeout=(3, 10)
        )
        
        if response.status_code == 200:
            data = response.json()
            conversations = data.get("payload", [])
            
            for conv in conversations[:10]:  # Limit to 10
                messages.append({
                    "platform": "chatwoot",
                    "id": conv.get("id"),
                    "inbox_id": conv.get("inbox_id"),
                    "status": conv.get("status"),
                    "messages_count": conv.get("messages_count", 0),
                    "created_at": conv.get("created_at"),
                    "channel": conv.get("channel", "unknown")
                })
    except Exception:
        pass
    
    # 2. Check Evolution API (WhatsApp)
    try:
        response = requests.get(
            f"http://{settings.LAB_HOST_SERVER2}:8080/instance/fetchInstances",
            headers={"apikey": secret_value('integration_2')},
            timeout=(3, 10)
        )
        
        if response.status_code == 200:
            instances = response.json()
            
            for instance in instances:
                messages.append({
                    "platform": "whatsapp",
                    "instance": instance.get("instanceName"),
                    "state": instance.get("instance", {}).get("state"),
                    "owner": instance.get("instance", {}).get("owner"),
                    "profile_name": instance.get("instance", {}).get("profileName")
                })
    except Exception:
        pass
    
    observed_at = datetime.now(timezone.utc).isoformat()
    
    # Calculate statistics
    chatwoot_count = sum(1 for m in messages if m.get("platform") == "chatwoot")
    whatsapp_count = sum(1 for m in messages if m.get("platform") == "whatsapp")
    
    return {
        "available": True,
        "source": "Chatwoot + Evolution API",
        "classification": "internal",
        "external_delegation": False,
        "observed_at": observed_at,
        "total_messages": len(messages),
        "chatwoot_conversations": chatwoot_count,
        "whatsapp_instances": whatsapp_count,
        "messages": messages
    }


def comm_whatsapp():
    """Get WhatsApp status and recent activity.
    
    Returns:
        WhatsApp instances and their status
    """
    instances = []
    
    try:
        response = requests.get(
            f"http://{settings.LAB_HOST_SERVER2}:8080/instance/fetchInstances",
            headers={"apikey": secret_value('integration_2')},
            timeout=(3, 10)
        )
        
        if response.status_code == 200:
            data = response.json()
            
            for instance in data:
                inst_info = instance.get("instance", {})
                instances.append({
                    "name": instance.get("instanceName"),
                    "state": inst_info.get("state"),
                    "owner": inst_info.get("owner"),
                    "profile_name": inst_info.get("profileName"),
                    "profile_pic_url": inst_info.get("profilePicUrl"),
                    "connected": inst_info.get("state") == "open"
                })
    except Exception:
        pass
    
    observed_at = datetime.now(timezone.utc).isoformat()
    
    # Calculate statistics
    connected = sum(1 for i in instances if i.get("connected"))
    disconnected = len(instances) - connected
    
    return {
        "available": True,
        "source": "Evolution API",
        "classification": "internal",
        "external_delegation": False,
        "observed_at": observed_at,
        "total_instances": len(instances),
        "connected": connected,
        "disconnected": disconnected,
        "instances": instances
    }
