"""Device connectors for IoT sensors and data capture devices.

Security: All device communication is validated and sandboxed.
No raw data is executed — only structured queries are allowed.
"""
import hashlib
import json
import logging
from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class DeviceType(str, Enum):
    SENSOR = "sensor"
    CAMERA = "camera"
    MICROPHONE = "microphone"
    NETWORK = "network"
    SYSTEM = "system"


class DeviceStatus(str, Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    ERROR = "error"
    UNKNOWN = "unknown"


class DeviceCapability(BaseModel):
    """What a device can do."""
    capability_id: str
    description: str
    data_format: str  # "json", "binary", "text"
    max_data_size: int = Field(default=1024 * 1024)  # 1MB default
    requires_auth: bool = True


class DeviceInfo(BaseModel):
    """Device metadata."""
    device_id: str
    device_type: DeviceType
    name: str
    status: DeviceStatus = DeviceStatus.UNKNOWN
    capabilities: list[DeviceCapability] = []
    last_seen: Optional[datetime] = None
    metadata: dict = Field(default_factory=dict)


class DeviceData(BaseModel):
    """Data captured from a device."""
    device_id: str
    capability_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    data: dict
    data_hash: str = ""
    classification: str = "internal"  # "internal", "private", "public"

    def __init__(self, **data):
        super().__init__(**data)
        # Calculate hash for integrity
        if not self.data_hash:
            self.data_hash = hashlib.sha256(
                json.dumps(self.data, sort_keys=True).encode()
            ).hexdigest()


class DeviceConnector:
    """Base class for device connectors."""

    def __init__(self, device_info: DeviceInfo):
        self.device = device_info
        self._connected = False

    async def connect(self) -> bool:
        """Establish connection to device."""
        raise NotImplementedError

    async def disconnect(self):
        """Close connection."""
        raise NotImplementedError

    async def query(self, capability_id: str, params: dict = None) -> DeviceData:
        """Query device capability.

        Security: All queries must be validated and sandboxed.
        No raw execution — only structured data retrieval.
        """
        if not self._connected:
            raise RuntimeError(f"Device {self.device.device_id} not connected")

        capability = next((c for c in self.device.capabilities if c.capability_id == capability_id), None)
        if not capability:
            raise ValueError(f"Capability {capability_id} not available")

        # Validate params
        if params and len(json.dumps(params)) > capability.max_data_size:
            raise ValueError("Query params exceed max size")

        # Execute query (to be implemented by subclasses)
        raw_data = await self._execute_query(capability_id, params or {})

        # Validate response size
        if len(json.dumps(raw_data)) > capability.max_data_size:
            raise ValueError("Response data exceeds max size")

        return DeviceData(
            device_id=self.device.device_id,
            capability_id=capability_id,
            data=raw_data,
            classification="internal"
        )

    async def _execute_query(self, capability_id: str, params: dict) -> dict:
        """Execute actual device query (implement in subclasses)."""
        raise NotImplementedError

    @property
    def is_connected(self) -> bool:
        return self._connected


class MockSensorConnector(DeviceConnector):
    """Mock sensor for testing."""

    async def connect(self) -> bool:
        self._connected = True
        self.device.status = DeviceStatus.ONLINE
        self.device.last_seen = datetime.now(timezone.utc)
        return True

    async def disconnect(self):
        self._connected = False
        self.device.status = DeviceStatus.OFFLINE

    async def _execute_query(self, capability_id: str, params: dict) -> dict:
        # Mock data
        if capability_id == "temperature":
            return {"value": 22.5, "unit": "celsius", "accuracy": 0.1}
        elif capability_id == "humidity":
            return {"value": 45.0, "unit": "percent", "accuracy": 1.0}
        else:
            raise ValueError(f"Unknown capability: {capability_id}")


class DeviceRegistry:
    """Registry of connected devices."""

    def __init__(self):
        self._devices: dict[str, DeviceConnector] = {}

    async def register(self, connector: DeviceConnector) -> str:
        """Register a device connector."""
        device_id = connector.device.device_id
        if device_id in self._devices:
            raise ValueError(f"Device {device_id} already registered")

        await connector.connect()
        self._devices[device_id] = connector
        logger.info(f"Device registered: {device_id}")
        return device_id

    async def unregister(self, device_id: str):
        """Unregister a device."""
        if device_id not in self._devices:
            raise ValueError(f"Device {device_id} not found")

        connector = self._devices[device_id]
        await connector.disconnect()
        del self._devices[device_id]
        logger.info(f"Device unregistered: {device_id}")

    def get(self, device_id: str) -> Optional[DeviceConnector]:
        """Get device connector by ID."""
        return self._devices.get(device_id)

    def list_devices(self) -> list[DeviceInfo]:
        """List all registered devices."""
        return [conn.device for conn in self._devices.values()]

    async def query_device(self, device_id: str, capability_id: str, params: dict = None) -> DeviceData:
        """Query a specific device capability."""
        connector = self.get(device_id)
        if not connector:
            raise ValueError(f"Device {device_id} not found")
        return await connector.query(capability_id, params)


# Global registry
device_registry = DeviceRegistry()
