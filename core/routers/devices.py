"""Device connector API routes."""
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from typing import Optional

from ..integrations.device_connectors import device_registry, DeviceInfo, DeviceType, DeviceCapability, DeviceStatus, DeviceConnector, MockSensorConnector
from ..guard.security import get_api_key
from ..logging_config import audit

router = APIRouter(prefix="/devices", tags=["devices"], dependencies=[Depends(get_api_key)])


class DeviceRegisterRequest(BaseModel):
    """Request to register a device."""
    device_id: str = Field(..., min_length=1, max_length=100)
    device_type: DeviceType
    name: str = Field(..., min_length=1, max_length=200)
    capabilities: list[DeviceCapability] = Field(default_factory=list)
    mock: bool = False  # Use mock connector for testing


class DeviceQueryRequest(BaseModel):
    """Request to query a device capability."""
    capability_id: str = Field(..., min_length=1, max_length=100)
    params: dict = Field(default_factory=dict)


@router.get("", response_model=list[DeviceInfo])
async def list_devices():
    """List all registered devices."""
    return device_registry.list_devices()


@router.get("/{device_id}", response_model=DeviceInfo)
async def get_device(device_id: str):
    """Get device info by ID."""
    connector = device_registry.get(device_id)
    if not connector:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Device not found"
        )
    return connector.device


@router.post("", status_code=status.HTTP_201_CREATED)
async def register_device(request: DeviceRegisterRequest):
    """Register a new device.

    Security: Device ID validated, capabilities sandboxed.
    """
    try:
        # Create device info
        device_info = DeviceInfo(
            device_id=request.device_id,
            device_type=request.device_type,
            name=request.name,
            capabilities=request.capabilities,
            status=DeviceStatus.OFFLINE
        )

        # Create connector
        if request.mock:
            connector = MockSensorConnector(device_info)
        else:
            # Placeholder for real connectors
            raise HTTPException(
                status_code=status.HTTP_501_NOT_IMPLEMENTED,
                detail="Real device connectors not yet implemented"
            )

        # Register
        device_id = await device_registry.register(connector)

        audit.event("device.registered", resource=device_id, actor="api")

        return {"device_id": device_id, "status": "registered"}

    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid device configuration"
        )


@router.delete("/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unregister_device(device_id: str):
    """Unregister a device."""
    try:
        await device_registry.unregister(device_id)
        audit.event("device.unregistered", resource=device_id, actor="api")
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Device not found"
        )


@router.post("/{device_id}/query")
async def query_device(device_id: str, request: DeviceQueryRequest):
    """Query a device capability.

    Security: All queries validated, responses sandboxed.
    """
    try:
        data = await device_registry.query_device(
            device_id,
            request.capability_id,
            request.params
        )

        audit.event("device.queried", resource=f"{device_id}:{request.capability_id}", actor="api")

        return {
            "device_id": data.device_id,
            "capability_id": data.capability_id,
            "data": data.data,
            "timestamp": data.timestamp.isoformat(),
            "data_hash": data.data_hash,
            "classification": data.classification
        }

    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid device query"
        )
    except RuntimeError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Device temporarily unavailable"
        )
